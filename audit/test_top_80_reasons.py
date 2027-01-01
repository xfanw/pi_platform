from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from audit.app_functions.planning import generate_top_80_candidates


class Top80ReasonTests(TestCase):
    def test_selected_parts_outside_record_prefix_are_marked_over_selected(self):
        records = [
            SimpleNamespace(part_number_snapshot=part, sap_location_id=1, price_snapshot=Decimal("200"), selected=False)
            for part in ("A", "A", "B", "C")
        ]
        candidates = [SimpleNamespace(part_number_snapshot=part, sap_location_id=1) for part in ("A", "B", "C")]
        plan = SimpleNamespace(target_count=4, map_limit=Decimal("100"))

        with (
            patch("audit.app_functions.planning.AuditRecord") as record_model,
            patch("audit.app_functions.planning.AuditCandidate") as candidate_model,
            patch("audit.app_functions.planning.eligible_audit_records", side_effect=lambda queryset: queryset),
        ):
            queryset = MagicMock()
            queryset.distinct.return_value.annotate.return_value.order_by.return_value = queryset
            queryset.__iter__.return_value = iter(records)
            record_model.objects.filter.return_value = queryset
            candidate_model.objects.filter.return_value = candidates

            self.assertEqual(generate_top_80_candidates(plan, 2, object()), (3, False))

        self.assertEqual(
            [candidate.selection_reason for candidate in candidates],
            ["Top 80% Value", "Top 80% Value (Over Selected)", "Top 80% Value (Over Selected)"],
        )
        self.assertEqual([record.selected for record in records], [True, False, True, True])
