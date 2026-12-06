from celery import shared_task
from core._imports_for_views import *
import time

from core.models import TestCeleryEnable
from site_setting.system_setting.sys_settings import SysSet


@shared_task
def send_welcome_email(user_id):
    time.sleep(10)
    return f"Email sent to user {user_id}"


def register_user(request):
    celery_enabled = SysSet().get_val("USE_CELERY")
    if celery_enabled:
        return_str = send_welcome_email.delay(42)
        TestCeleryEnable.objects.create(my_str=f"Celery Enabled {return_str}")
        return json_success(f"Celery Enabled {return_str}")
    else:
        return_str = send_welcome_email(42)
        TestCeleryEnable.objects.create(my_str=f"Celery Disabled {return_str}")
        return json_error(f"Celery Disabled {return_str}.")
