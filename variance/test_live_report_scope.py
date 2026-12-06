from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from cycles.models import CycleSAPLocation, PICycle, PartMaster
from site_setting.models import Plant, SAPLocation
from variance.models import CycleVariance


class LiveReportScopeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="report_user", password="test")
        self.client.force_login(self.user)
        self.plant = Plant.objects.create(code="PLANT", name="Plant")
        self.cycle = PICycle.objects.create(plant=self.plant, name="Open", status="OPEN")
        self.allowed = self.make_variance("A001", "Warehouse", "PN1", "BU1", 10)
        self.other = self.make_variance("B002", "Production", "PN2", "BU2", 20)
        patches = (
            patch("variance.app_views.live_report.get_basic_info", return_value={"plant_ref": self.plant, "cycle_ref": self.cycle}),
            patch("variance.app_views.live_report.check_permission", return_value=(True, "")),
            patch("variance.app_views.live_report.is_global_manager", return_value=False),
            patch("variance.app_views.live_report.is_plant_manager", return_value=False),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.scope_patch = patch("variance.app_views.live_report.my_sap_loc", return_value={"A001"})
        self.scope_mock = self.scope_patch.start()
        self.addCleanup(self.scope_patch.stop)

    def make_variance(self, code, department, part_number, business_unit, quantity):
        location = SAPLocation.objects.create(
            plant=self.plant, code=code, department=department, inventory_type="FII_OWNED", allowed_entry_methods="[]"
        )
        CycleSAPLocation.objects.create(plant=self.plant, cycle=self.cycle, sap_location=location)
        part = PartMaster.objects.create(cycle=self.cycle, part_number=part_number, business_unit=business_unit, price=1)
        return CycleVariance.objects.create(
            plant=self.plant, cycle=self.cycle, part=part, sap_location=location,
            sap_code=code, sap_department=department, sap_inventory_type="FII_OWNED",
            sap_quantity=quantity, count_quantity=quantity + 1, variance_quantity=1, map_price=1, variance_value=1,
        )

    def test_scoped_choices_and_results_keep_unscoped_totals(self):
        response = self.client.get(reverse("variance:variance_live_report"), {"show": "all"})
        self.assertEqual(response.context["department_list"], ["Warehouse"])
        self.assertEqual([item["code"] for item in response.context["sap_list"]], ["A001"])
        self.assertEqual(response.context["bu_list"], ["BU1"])
        self.assertEqual([row["part"].part_number for row in response.context["current_page_obj"]], ["PN1"])
        self.assertEqual(response.context["tk_book_value"], 30)
        self.assertEqual(response.context["tk_book_value_filtered"], 10)

    def test_filter_cannot_expand_scope(self):
        response = self.client.get(reverse("variance:variance_live_report"), {"sap_location": "B002", "show": "all"})
        self.assertEqual(response.context["tk_book_value"], 30)
        self.assertEqual(response.context["tk_book_value_filtered"], 0)
        self.assertEqual(response.context["tk_locations"], [])

    def test_empty_scope_still_shows_unchanged_total(self):
        self.scope_mock.return_value = set()
        response = self.client.get(reverse("variance:variance_live_report"), {"show": "all"})
        self.assertEqual(response.context["sap_list"], [])
        self.assertEqual(response.context["tk_book_value"], 30)
        self.assertEqual(response.context["tk_book_value_filtered"], 0)

    def test_admins_keep_all_locations(self):
        for name in ("is_global_manager", "is_plant_manager"):
            with self.subTest(role=name), patch(f"variance.app_views.live_report.{name}", return_value=True):
                self.scope_mock.reset_mock()
                response = self.client.get(reverse("variance:variance_live_report"), {"show": "all"})
                self.assertEqual({item["code"] for item in response.context["sap_list"]}, {"A001", "B002"})
                self.scope_mock.assert_not_called()

    def test_export_uses_same_scope_and_location_filter(self):
        with patch("variance.app_views.live_report.variance_export_excel_bytes", return_value=b"xlsx") as generate:
            self.client.get(reverse("variance:variance_export"), {"sap_location": "A001", "show": "all"})
        context, variances, tk_locations, cs_locations = generate.call_args.args
        self.assertEqual(list(context["curr_var_set"].values_list("pk", flat=True)), [self.allowed.pk])
        self.assertEqual(list(variances.values_list("pk", flat=True)), [self.allowed.pk])
        self.assertEqual([item["code"] for item in tk_locations], ["A001"])
        self.assertEqual(cs_locations, [])
