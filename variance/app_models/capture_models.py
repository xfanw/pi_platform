import uuid

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.constants import PRICE_MAX_DIGITS, PRICE_DECIMAL_PLACES, QUANTITY_DECIMAL_PLACES, QUANTITY_MAX_DIGITS
from count.models import CountRecord
from cycles.models import PICycle, PartMaster
from site_setting.models import SAPLocation
from variance.app_models.vairiance_models import CycleVariance

# class CaptureType(models.TextChoices):
#     CHECKPOINT = "CHECKPOINT", "Checkpoint - Any time"
#     BASELINE = "BASELINE", "Baseline - PI day"
#     FIVE_DAY_FINAL = "FIVE_DAY_FINAL", "5-Day Final"
#     CLOSE_FINAL = "CLOSE_FINAL", "PI Close Final"


class PICapture(models.Model):
    capture_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cycle = models.ForeignKey(PICycle, on_delete=models.CASCADE, related_name="captures")
    name = models.CharField(max_length=160)
    capture_type = models.CharField(max_length=24)  # "CHECKPOINT", "BASELINE", "FIVE_DAY_FINAL", "CLOSE_FINAL"
    note = models.CharField(max_length=500, blank=True)
    captured_at = models.DateTimeField(auto_now_add=True)
    captured_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="pi_captures_created")

    tk_book_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    tk_book_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES, default=0)
    tk_count_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    tk_count_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES, default=0)
    tk_variance_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    tk_absolute_variance = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    tk_variance_accuracy = models.DecimalField(max_digits=12, decimal_places=6, default=100)
    tk_absolute_variance_accuracy = models.DecimalField(max_digits=12, decimal_places=6, default=100)

    cs_line_count = models.PositiveIntegerField(default=0)
    cs_average_pn_quantity_accuracy = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    cs_absolute_quantity_variance = models.DecimalField(
        max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES, default=0
    )

    part_count = models.PositiveIntegerField(default=0)
    variance_line_count = models.PositiveIntegerField(default=0)
    count_record_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-captured_at"]
        constraints = [
            models.UniqueConstraint(fields=["cycle", "name"], name="uq_capture_cycle_name"),
            models.UniqueConstraint(
                fields=["cycle"],
                condition=Q(capture_type="BASELINE"),
                name="uq_capture_cycle_baseline",
            ),
            models.UniqueConstraint(
                fields=["cycle"],
                condition=Q(capture_type="FIVE_DAY_FINAL"),
                name="uq_capture_cycle_5day_final",
            ),
            models.UniqueConstraint(
                fields=["cycle"],
                condition=Q(capture_type="CLOSE_FINAL"),
                name="uq_capture_cycle_close_final",
            ),
        ]
        indexes = [models.Index(fields=["cycle", "captured_at"], name="capture_cycle_time_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("PI Captures are immutable evidence and cannot be edited.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("PI Captures are immutable evidence and cannot be deleted.")


class CaptureVarianceLine(models.Model):
    capture = models.ForeignKey(PICapture, on_delete=models.CASCADE, related_name="capture_lines")
    source_part = models.ForeignKey(PartMaster, on_delete=models.CASCADE, related_name="capture_lines")
    source_sap_location = models.ForeignKey(SAPLocation, on_delete=models.CASCADE, related_name="capture_lines")
    variance = models.ForeignKey(CycleVariance, on_delete=models.CASCADE, related_name="capture_lines")

    part_number = models.CharField(max_length=80)
    description = models.CharField(max_length=500, blank=True)
    business_unit = models.CharField(max_length=80, blank=True)
    department = models.CharField(max_length=120)
    sap_location = models.CharField(max_length=16)
    inventory_type = models.CharField(max_length=2)

    moving_average_price = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    book_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    count_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    variance_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    book_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    count_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    variance_value = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    quantity_accuracy = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    resolution_status = models.CharField(max_length=24, blank=True)
    resolution_reason = models.CharField(max_length=240, blank=True)
    sap_document_number = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["part_number", "sap_location"]
        constraints = [
            models.UniqueConstraint(
                fields=["capture", "source_part", "source_sap_location"],
                name="uq_capture_variance_grain",
            )
        ]


class CaptureCountRecord(models.Model):
    capture = models.ForeignKey(PICapture, on_delete=models.CASCADE, related_name="capture_records")
    source_count_record = models.ForeignKey(CountRecord, on_delete=models.CASCADE, related_name="capture_records")
    source_part = models.ForeignKey(PartMaster, on_delete=models.CASCADE, related_name="capture_records")
    source_sap_location = models.ForeignKey(SAPLocation, on_delete=models.CASCADE, related_name="capture_records")
    source = models.CharField(max_length=16)
    sap_location = models.CharField(max_length=16)
    physical_location = models.CharField(max_length=160, blank=True)
    sub_location = models.CharField(max_length=160, blank=True)
    tag_number = models.CharField(max_length=80, blank=True)
    original_part_number = models.CharField(max_length=80)
    effective_part_number = models.CharField(max_length=80)
    description = models.CharField(max_length=500, blank=True)
    original_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    effective_quantity = models.DecimalField(max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES)
    counter_name = models.CharField(max_length=160, blank=True)
    counter_employee_id = models.CharField(max_length=80, blank=True)
    entered_by = models.CharField(max_length=150, blank=True)
    entered_at = models.DateTimeField()
    accepted_at = models.DateTimeField()
    has_applied_correction = models.BooleanField(default=False)

    class Meta:
        ordering = ["sap_location", "effective_part_number", "entered_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["capture", "source_count_record"],
                name="uq_capture_source_count_record",
            )
        ]
