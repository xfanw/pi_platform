import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("variance", "0003_picapture_file_record"),
    ]

    operations = [
        migrations.AddField(
            model_name="picapture",
            name="processing_status",
            field=models.CharField(default="COMPLETE", max_length=16),
        ),
        migrations.CreateModel(
            name="CaptureStagedRow",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=16)),
                ("payload", models.JSONField()),
                (
                    "capture",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="staged_rows",
                        to="variance.picapture",
                    ),
                ),
            ],
        ),
    ]
