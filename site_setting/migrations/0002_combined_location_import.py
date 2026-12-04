from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("site_setting", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="tempsublocationdetail",
            name="sap_location",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to="site_setting.saplocation"),
        ),
        migrations.AddField(
            model_name="tempsublocationdetail",
            name="physical_location_name",
            field=models.CharField(blank=True, default="", max_length=160),
        ),
    ]
