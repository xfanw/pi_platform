from django.db import models

from core.models import TimeStampedModel
from core.constants import PRICE_DECIMAL_PLACES, PRICE_MAX_DIGITS
from cycles.app_models.cycle_models import PICycle
from django.contrib.auth.models import User

from variance.app_models.vairiance_models import CycleVariance, VarianceResolution


class PostBatch(TimeStampedModel):
    cycle = models.ForeignKey(PICycle, on_delete=models.CASCADE, related_name="post_batches")
    name = models.CharField(max_length=160)
    status = models.CharField(max_length=12, default="Draft")  # ["Draft", "Posted", "Cancelled"]
    note = models.CharField(max_length=500, blank=True)
    sap_document_number = models.CharField(max_length=80, blank=True)
    posting_date = models.DateField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="post_batches_confirmed")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle", "name"], name="uq_post_batch_cycle_name")]
        ordering = ["-created_at"]


class PostBatchLine(models.Model):
    batch = models.ForeignKey(PostBatch, on_delete=models.CASCADE, related_name="lines")
    variance = models.ForeignKey(CycleVariance, on_delete=models.CASCADE, related_name="post_batch_lines")
    resolution = models.ForeignKey(VarianceResolution, on_delete=models.CASCADE, related_name="post_batch_lines")
    part_number_snapshot = models.CharField(max_length=80)
    variance_quantity_snapshot = models.DecimalField(max_digits=22, decimal_places=4)
    variance_value_snapshot = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=PRICE_DECIMAL_PLACES, default=0)
    movement_type = models.CharField(max_length=3)
    is_included = models.BooleanField(default=True)
    exclusion_note = models.CharField(max_length=240, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "resolution"], name="uq_post_batch_line")]
