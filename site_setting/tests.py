from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from core.excel_file_handler.sap_location import sap_location_excel_bytes
from cycles.app_functions.cycle import add_sap_location_to_cycle
from cycles.models import CycleSAPLocation, PICycle
from site_setting.models import Plant, SAPLocation, TempSAPLocationMain


class SAPLocationUploadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="test")
        self.client.force_login(self.user)
        self.plant = Plant.objects.create(code="PLANT", name="Plant")
        self.cycle = PICycle.objects.create(plant=self.plant, name="Open", status="OPEN")
        self.context = {"plant_ref": self.plant, "cycle_ref": self.cycle}
        self.context_patch = patch("site_setting.app_views.sap_location_upload.get_basic_info", return_value=self.context)
        self.permission_patch = patch("site_setting.app_views.sap_location_upload.check_permission", return_value=(True, ""))
        self.choices = (
            ["Warehouse"],
            ["FII_OWNED"],
            ["WMS Feed", "Tag / Manual Key-in", "Count Upload", "Virtual Tag Scan"],
        )
        self.choices_patch = patch("site_setting.app_views.sap_location_upload._choices", return_value=self.choices)
        self.context_mock = self.context_patch.start()
        self.permission_mock = self.permission_patch.start()
        self.choices_patch.start()
        self.addCleanup(self.context_patch.stop)
        self.addCleanup(self.permission_patch.stop)
        self.addCleanup(self.choices_patch.stop)

    def upload(self, rows):
        workbook = load_workbook(BytesIO(sap_location_excel_bytes(*self.choices)))
        for row in rows:
            workbook["SAP Locations"].append(row)
        data = BytesIO()
        workbook.save(data)
        workbook.close()
        uploaded = SimpleUploadedFile(
            "locations.xlsx",
            data.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        return self.client.post(reverse("site_setting:sap_location_file_upload"), {"sap_location_file": uploaded})

    def test_duplicates_are_skipped_and_new_locations_join_the_cycle(self):
        existing = SAPLocation.objects.create(
            plant=self.plant, code="old", department="Original", inventory_type="FII_OWNED", allowed_entry_methods="[]"
        )
        self.upload([
            ["Warehouse", "OLD", "", "FII_OWNED", False, False, False, False],
            ["Warehouse", "new", "Building A", "FII_OWNED", True, "false", "TRUE", False],
            ["Warehouse", "NEW", "", "FII_OWNED", False, False, False, False],
        ])
        batch = TempSAPLocationMain.objects.get()
        self.assertEqual((batch.ready_count, batch.skipped_row, batch.error_count), (1, 2, 0))
        url = reverse("site_setting:sap_location_batch_confirm", args=[batch.pk])
        self.client.post(url)
        batch.refresh_from_db()
        existing.refresh_from_db()
        new = SAPLocation.objects.get(plant=self.plant, code="NEW")
        self.assertEqual(existing.department, "Original")
        self.assertEqual(new.configured_entry_methods, ["WMS Feed", "Count Upload"])
        self.assertTrue(CycleSAPLocation.objects.filter(cycle=self.cycle, sap_location=new, is_active=True).exists())
        self.assertEqual((batch.status, batch.imported_count, batch.skipped_row), ("Imported", 1, 2))
        self.client.post(url)
        self.assertEqual(SAPLocation.objects.filter(plant=self.plant, code="NEW").count(), 1)

    def test_invalid_rows_block_the_entire_import(self):
        self.upload([
            ["Warehouse", "GOOD", "", "FII_OWNED", False, False, False, False],
            ["Unknown", "BAD", "", "FII_OWNED", False, False, False, False],
        ])
        batch = TempSAPLocationMain.objects.get()
        self.assertEqual(batch.error_count, 1)
        self.client.post(reverse("site_setting:sap_location_batch_confirm", args=[batch.pk]))
        self.assertFalse(SAPLocation.objects.filter(plant=self.plant).exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "Preview")

    def test_long_fields_and_invalid_methods_are_rejected(self):
        self.upload([["Warehouse", "X" * 17, "A" * 161, "FII_OWNED", "Unknown", False, False, False]])
        row = TempSAPLocationMain.objects.get().rows.get()
        self.assertFalse(row.is_valid)
        self.assertEqual(len(row.validation_errors), 3)

    def test_concurrent_duplicate_is_skipped(self):
        self.upload([["Warehouse", "NEW", "", "FII_OWNED", False, False, False, False]])
        batch = TempSAPLocationMain.objects.get()
        SAPLocation.objects.create(plant=self.plant, code="new", department="Original", inventory_type="FII_OWNED")
        self.client.post(reverse("site_setting:sap_location_batch_confirm", args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual((batch.imported_count, batch.skipped_row), (0, 1))
        self.assertTrue(batch.rows.get().is_skipped)
        self.assertEqual(SAPLocation.objects.get(plant=self.plant).department, "Original")

    def test_confirmation_requires_permission_post_and_matching_plant(self):
        self.upload([["Warehouse", "NEW", "", "FII_OWNED", False, False, False, False]])
        batch = TempSAPLocationMain.objects.get()
        url = reverse("site_setting:sap_location_batch_confirm", args=[batch.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.permission_mock.return_value = (False, "Denied")
        self.client.post(url)
        self.permission_mock.return_value = (True, "")
        other_plant = Plant.objects.create(code="OTHER", name="Other")
        self.context_mock.return_value = {"plant_ref": other_plant, "cycle_ref": None}
        self.client.post(url)
        self.assertFalse(SAPLocation.objects.exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "Preview")

    def test_cycle_failure_rolls_back_locations_and_batch(self):
        self.upload([
            ["Warehouse", "ONE", "", "FII_OWNED", False, False, False, False],
            ["Warehouse", "TWO", "", "FII_OWNED", False, False, False, False],
        ])
        batch = TempSAPLocationMain.objects.get()

        def sync_cycle(cycle, location, user):
            if location.code == "TWO":
                raise IntegrityError("Test failure")
            add_sap_location_to_cycle(cycle, location, user)

        with patch("site_setting.app_views.sap_location_upload.add_sap_location_to_cycle", side_effect=sync_cycle):
            self.client.post(reverse("site_setting:sap_location_batch_confirm", args=[batch.pk]))
        self.assertFalse(SAPLocation.objects.exists())
        self.assertFalse(CycleSAPLocation.objects.exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "Preview")

    def test_template_includes_current_choices(self):
        response = self.client.get(reverse("site_setting:sap_location_template_download"))
        workbook = load_workbook(BytesIO(response.content))
        self.addCleanup(workbook.close)
        self.assertEqual(workbook["SAP Locations"]["B1"].value, "SAP Location")
        self.assertEqual(
            [cell.value for cell in workbook["SAP Locations"][1]][4:],
            self.choices[2],
        )
        validation = workbook["SAP Locations"].data_validations.dataValidation[0]
        self.assertEqual(validation.formula1, '"TRUE,FALSE"')
        self.assertTrue(validation.showErrorMessage)
        self.assertIn("E2", validation)
        self.assertIn("H1048576", validation)
        self.assertEqual(workbook["Choices"]["A2"].value, "Warehouse")
        for column, name, source in (
            ("A", "SAPOwnershipChoices", "'Choices'!$A$2:$A$2"),
            ("D", "SAPInventoryTypeChoices", "'Choices'!$B$2:$B$2"),
        ):
            dropdown = next(item for item in workbook["SAP Locations"].data_validations.dataValidation if f"{column}2" in item)
            self.assertEqual(dropdown.formula1, f"={name}")
            self.assertTrue(dropdown.showErrorMessage)
            self.assertIn(f"{column}1048576", dropdown)
            self.assertEqual(workbook.defined_names[name].value, source)

    def test_count_methods_require_true_or_false(self):
        self.upload([
            ["Warehouse", "GOOD", "", "FII_OWNED", False, False, False, False],
            ["Warehouse", "BAD", "", "FII_OWNED", None, "yes", 0, False],
        ])
        batch = TempSAPLocationMain.objects.get()
        row = batch.rows.get(code="BAD")
        self.assertEqual(len(row.validation_errors), 3)
        self.client.post(reverse("site_setting:sap_location_batch_confirm", args=[batch.pk]))
        self.assertFalse(SAPLocation.objects.exists())

    def test_empty_or_invalid_workbook_is_rejected(self):
        self.upload([])
        self.client.post(
            reverse("site_setting:sap_location_file_upload"),
            {"sap_location_file": SimpleUploadedFile("bad.xlsx", b"not an xlsx")},
        )
        self.assertFalse(TempSAPLocationMain.objects.exists())
