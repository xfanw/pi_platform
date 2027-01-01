from django.db import migrations


def add_training_permissions(apps, schema_editor):
    RoleApp = apps.get_model("access_control", "RoleApp")
    RoleAction = apps.get_model("access_control", "RoleAction")
    RoleApp.objects.get_or_create(app_name="Training", defaults={"app_order": 1})
    for role, can_edit in (
        ("Global Admin", True),
        ("Plant Admin", True),
        ("Data Entry", False),
        ("Varience Viewer", False),
        ("Varience Approver", False),
        ("CM", False),
    ):
        RoleAction.objects.get_or_create(role=role, access_page_id="Training", defaults={"can_edit": can_edit})


class Migration(migrations.Migration):
    dependencies = [
        ("access_control", "0004_roleapp_enabled_roleapp_group_name_and_more"),
        ("training", "0001_initial"),
    ]

    operations = [migrations.RunPython(add_training_permissions, migrations.RunPython.noop)]
