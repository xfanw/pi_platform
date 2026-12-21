from django.db import migrations
from django.db.models import Q


def backfill_is_cs(apps, schema_editor):
    variance = apps.get_model("variance", "CycleVariance")
    rows = variance.objects.using(schema_editor.connection.alias)
    rows.update(is_cs=False)
    rows.filter(Q(sap_location__inventory_type="CONSIGNED") | Q(part__cs_part=True)).update(is_cs=True)


class Migration(migrations.Migration):

    dependencies = [
        ("cycles", "0004_partmaster_cs_part_temppartdetail_cs_part"),
        ("variance", "0005_cyclevariance_is_cs"),
    ]

    operations = [
        migrations.RunPython(backfill_is_cs, migrations.RunPython.noop),
    ]
