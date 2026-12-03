from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase

from count.models import CycleTagDetail
from cycles.app_views.cycle_tags import tag_batch_confirm
from cycles.models import CycleTagRange, PICycle, TempCycleTagDetail, TempCycleTagMain
from site_setting.models import PhysicalLocation, Plant, SAPLocation


class TagBatchConfirmTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tag-user")
        self.plant = Plant.objects.create(code="P", name="Plant")
        self.cycle = PICycle.objects.create(plant=self.plant, name="Cycle", status="OPEN")
        self.sap = SAPLocation.objects.create(plant=self.plant, code="SAP", inventory_type="FII_OWNED")
        self.location = PhysicalLocation.objects.create(plant=self.plant, sap_location=self.sap, name="Location")
        self.batch = TempCycleTagMain.objects.create(
            plant=self.plant, cycle=self.cycle, source_filename="tags.xlsx", status="Preview"
        )
        self.add_row(1, 10, 1010)
        self.add_row(2, 1020, 1020)

    def add_row(self, number, start, end, is_valid=True):
        return TempCycleTagDetail.objects.create(
            batch=self.batch, plant=self.plant, cycle=self.cycle, row_number=number,
            sap_location=self.sap, physical_location=self.location,
            start_number=start, end_number=end, is_valid=is_valid,
        )

    def confirm(self):
        request = RequestFactory().post("/")
        request.user = self.user
        with patch("cycles.app_views.cycle_tags.get_basic_info", return_value={"plant_ref": self.plant, "cycle_ref": self.cycle}), \
             patch("cycles.app_views.cycle_tags.check_permission", return_value=(True, "")), \
             patch("cycles.app_views.cycle_tags.messages"):
            return tag_batch_confirm(request, self.batch.pk)

    def test_imports_multiple_ranges_and_rejects_repeated_confirmation(self):
        self.confirm()
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, "Imported")
        self.assertEqual(self.batch.imported_count, 2)
        self.assertEqual(CycleTagRange.objects.filter(cycle=self.cycle).count(), 2)
        self.assertEqual(CycleTagDetail.objects.count(), 1002)
        self.assertTrue(CycleTagDetail.objects.filter(tag_number=1010).exists())
        self.assertTrue(CycleTagDetail.objects.filter(tag_number=1020).exists())
        self.confirm()
        self.assertEqual(CycleTagRange.objects.filter(cycle=self.cycle).count(), 2)
        self.assertEqual(CycleTagDetail.objects.count(), 1002)

    def test_invalid_row_cannot_be_confirmed(self):
        TempCycleTagDetail.objects.filter(batch=self.batch, row_number=2).update(is_valid=False)
        self.confirm()
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, "Preview")
        self.assertFalse(CycleTagRange.objects.exists())
        self.assertFalse(CycleTagDetail.objects.exists())

    def test_conflict_rolls_back_all_ranges_and_tag_chunks(self):
        existing = CycleTagRange.objects.create(
            plant=self.plant, cycle=self.cycle, sap_location=self.sap, physical_location=self.location,
            start_number=1020, end_number=1020, tag_count=1,
        )
        CycleTagDetail.objects.create(tag_range=existing, tag_number=1020)
        self.confirm()
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, "Preview")
        self.assertEqual(list(CycleTagRange.objects.values_list("pk", flat=True)), [existing.pk])
        self.assertEqual(list(CycleTagDetail.objects.values_list("tag_number", flat=True)), [1020])
