from django.db import models
from core.models import ActiveModel, PIFileSystem
from site_setting.models import Plant


# Create your models here.
class TrainingDocs(ActiveModel):
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    category_name = models.CharField(max_length=64, blank=True)
    file_record = models.ForeignKey(PIFileSystem, on_delete=models.CASCADE, related_name="training", null=True, blank=True)
    file_type = models.CharField(max_length=64, blank=True)  # Video, Doc, Pic etc

    plant = models.ForeignKey(Plant, on_delete=models.SET_NULL, related_name="training_docs", null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    size_bytes = models.BigIntegerField(null=True, blank=True)

    tags = models.CharField(
        max_length=255,
        blank=True,
        help_text="Comma-separated tags for search/filter.",
    )

    version = models.PositiveIntegerField(
        default=1,
        help_text="Version for the same training topic if needed.",
    )

    def __str__(self):
        return f"{self.title} ({self.id})"

    @property
    def display_name(self):
        if self.code:
            return f"{self.code} - {self.title}"
        return self.title
