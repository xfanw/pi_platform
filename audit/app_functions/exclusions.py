from django.db.models import Exists, OuterRef, Q

from cycles.models import ExcludedPart


def _eligible_audit_rows(queryset, part_filter):
    exclusions = ExcludedPart.objects.filter(
        cycle_id=OuterRef("plan__cycle_id"),
        **part_filter,
    ).filter(Q(sap_location__isnull=True) | Q(sap_location_id=OuterRef("sap_location_id")))
    return queryset.filter(Q(plan__status="Submitted") | ~Exists(exclusions))


def eligible_audit_records(queryset):
    return _eligible_audit_rows(queryset, {"part__part_number": OuterRef("part_number_snapshot")})


def eligible_audit_candidates(queryset):
    return _eligible_audit_rows(queryset, {"part_id": OuterRef("part_id")})
