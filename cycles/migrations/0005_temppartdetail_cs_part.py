from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("cycles", "0004_partmaster_cs_part"),
    ]

    operations = [
        migrations.AddField(
            model_name="temppartdetail",
            name="cs_part",
            field=models.BooleanField(default=False),
        ),
    ]
