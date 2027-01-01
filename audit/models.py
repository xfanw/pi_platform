from django.db import models
from django.db.models import Q
from core.constants import PRICE_DECIMAL_PLACES, PRICE_MAX_DIGITS, QUANTITY_DECIMAL_PLACES, QUANTITY_MAX_DIGITS
from core.models import TimeStampedModel
from count.models import CountRecord, CycleTagDetail
from cycles.app_models.cycle_models import PICycle
from cycles.app_models.inventory_models import PartMaster
from site_setting.models import PhysicalLocation, SAPLocation, SubLocation
from django.contrib.auth.models import User

from variance.models import CycleVariance

# Create your models here.


class AuditPlan(TimeStampedModel):
    cycle = models.ForeignKey(PICycle, on_delete=models.CASCADE, related_name="audit_plans")
    department = models.CharField(max_length=160)  # SAP Department
    name = models.CharField(max_length=160)
    auditors = models.PositiveIntegerField()
    pages_per_auditor = models.PositiveIntegerField()
    rows_per_page = models.PositiveIntegerField()
    target_count = models.PositiveIntegerField()
    map_limit = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=100)

    value_pct = models.DecimalField(max_digits=5, decimal_places=2, default=85)
    map_pct = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    variance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=5)
    real_top_80_count = models.PositiveIntegerField(default=0)
    real_map_count = models.PositiveIntegerField(default=0)
    real_variance_count = models.PositiveIntegerField(default=0)
    real_total_count = models.PositiveIntegerField(default=0)

    status = models.CharField(max_length=24)  # Draft, Finalized, In Process, Submitted
    finalized_at = models.DateTimeField(null=True, blank=True)
    results_submitted_at = models.DateTimeField(null=True, blank=True)
    row_version = models.PositiveBigIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cycle", "name"], name="uq_audit_plan_cycle_name"),
            models.CheckConstraint(
                condition=Q(auditors__gte=1, pages_per_auditor__gte=1),
                name="ck_audit_plan_positive_capacity",
            ),
        ]
        indexes = [models.Index(fields=["cycle", "status"], name="audit_plan_cycle_status_idx")]


class AuditCandidate(TimeStampedModel):
    plan = models.ForeignKey(AuditPlan, on_delete=models.CASCADE, related_name="candidates")
    sap_location = models.ForeignKey(SAPLocation, on_delete=models.CASCADE, related_name="audit_candidates")
    part = models.ForeignKey(PartMaster, on_delete=models.CASCADE, related_name="audit_candidates")
    variance_record = models.ForeignKey(
        CycleVariance, null=True, blank=True, on_delete=models.CASCADE, related_name="audit_candidates"
    )
    part_number_snapshot = models.CharField(max_length=80)
    description_snapshot = models.CharField(max_length=500, blank=True)
    book_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    map_price = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    variance_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    abs_variance = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)

    count_records = models.PositiveIntegerField()
    location_count = models.PositiveIntegerField(default=0)
    sub_location_count = models.PositiveIntegerField(default=0)
    tag_count = models.PositiveIntegerField(default=0)

    coverage_pct = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    selected_records = models.PositiveIntegerField(default=0)
    selection_reason = models.CharField(max_length=63, blank=True)  # Top 80% Value, High Value, High Abs Variance, Manual Select

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "sap_location", "part"],
                name="uq_audit_candidate_group",
            ),
            models.CheckConstraint(
                condition=Q(selected_records__lte=models.F("count_records")),
                name="ck_audit_candidate_selected_limit",
            ),
        ]
        indexes = [models.Index(fields=["plan", "selected_records"], name="audit_candidate_selected_idx")]

    @property
    def unselected_count_records(self):
        return self.count_records - self.selected_records


class AuditRecord(TimeStampedModel):
    plan = models.ForeignKey(AuditPlan, on_delete=models.CASCADE, related_name="records")
    candidate = models.ForeignKey(AuditCandidate, on_delete=models.CASCADE, related_name="records", null=True)
    sap_location = models.ForeignKey(SAPLocation, on_delete=models.CASCADE, related_name="audit_records", null=True)
    physical_location = models.ForeignKey(PhysicalLocation, on_delete=models.CASCADE, related_name="audit_records", null=True)
    sub_location = models.ForeignKey(SubLocation, on_delete=models.CASCADE, related_name="audit_records", null=True)
    tag_number = models.ForeignKey(CycleTagDetail, on_delete=models.CASCADE, related_name="audit_records", null=True)
    source_count_record = models.ForeignKey(CountRecord, on_delete=models.CASCADE, related_name="audit_records")
    variance = models.ForeignKey(CycleVariance, on_delete=models.CASCADE, related_name="audit_records", null=True)

    sap_location_code = models.CharField(max_length=16, blank=True, null=True)
    physical_location_snapshot = models.CharField(max_length=160, blank=True, null=True)
    sub_location_snapshot = models.CharField(max_length=160, blank=True, null=True)
    tag_number_snapshot = models.CharField(max_length=80, blank=True, null=True)
    part_number_snapshot = models.CharField(max_length=80)
    count_quantity_snapshot = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    price_snapshot = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    selected = models.BooleanField(default=False)
    locked = models.BooleanField(default=False)

    page_number = models.IntegerField(default=0)
    auditor_number = models.IntegerField(default=0)
    result_status = models.CharField(max_length=31, default="Pending")  # Pending, Correct, Error, Unable / Not Counted
    audit_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES, null=True, blank=True)
    error_type = models.CharField(max_length=24, null=True, blank=True)  # Wrong Quantity, Wrong Part Number, Other
    corrected_part = models.CharField(max_length=80, blank=True, null=True)
    result_comment = models.CharField(max_length=500, blank=True)
    auditor_name = models.CharField(max_length=160, blank=True)
    completed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="completed_audit_records")
    completed_at = models.DateTimeField(null=True, blank=True)
    correction = models.JSONField(default=list, blank=True)
    # count_correction = models.OneToOneField(
    #     CountCorrection, null=True, blank=True, on_delete=models.CASCADE, related_name="audit_record"
    # )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "source_count_record"],
                name="uq_audit_plan_source_record",
            )
        ]
        indexes = [
            models.Index(fields=["plan", "page_number"], name="audit_record_page_idx"),
            models.Index(fields=["plan", "result_status"], name="audit_record_status_idx"),
        ]

    @property
    def editable(self):
        return not self.audit_corrections.filter(status__in=["Approved", "Applied", "Rejected"]).exists()


class AuditCorrection(TimeStampedModel):
    plan = models.ForeignKey(AuditPlan, on_delete=models.CASCADE, related_name="audit_corrections", null=True, blank=True)
    count_record = models.ForeignKey(CountRecord, on_delete=models.CASCADE, related_name="audit_corrections")
    original_part = models.ForeignKey(
        PartMaster, null=True, blank=True, on_delete=models.CASCADE, related_name="original_audit_corrections"
    )
    corrected_part = models.ForeignKey(PartMaster, null=True, blank=True, on_delete=models.CASCADE, related_name="audit_corrections")
    audit_record = models.ForeignKey(AuditRecord, null=True, blank=True, on_delete=models.CASCADE, related_name="audit_corrections")
    variance = models.ForeignKey(CycleVariance, on_delete=models.CASCADE, related_name="audit_corrections", null=True)

    corrected_quantity = models.DecimalField(
        max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES, null=True, blank=True
    )
    corrected_part_snapshot = models.CharField(max_length=160, blank=True)
    reason_code = models.CharField(max_length=80)
    comment = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=16)  # Submitted, Approved, Applied, Rejected
    submitted_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="submitted_audit_corrections")
    submitted_at = models.DateTimeField()

    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="reviewed_audit_corrections")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    review_comment = models.CharField(max_length=500, blank=True)
    applied_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="applied_audit_corrections")
    effective_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["count_record", "effective_at"],
                name="counting_co_count_r_556488_idx",
            ),
            models.Index(
                fields=["status", "submitted_at"],
                name="count_corr_status_time_idx",
            ),
        ]
