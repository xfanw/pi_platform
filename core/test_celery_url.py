import logging

from kombu.exceptions import OperationalError

from core._imports_for_views import *

from core.models import TestCeleryEnable
from core.tasks import send_welcome_email
from site_setting.system_setting.sys_settings import SysSet

logger = logging.getLogger(__name__)


@login_required
def register_user(request):
    curr_user = request.user

    celery_enabled = SysSet().get_val("USE_CELERY")
    if celery_enabled:
        try:
            TestCeleryEnable.objects.create(my_str=f"Celery Enabled Before Task", created_by=curr_user)
            return_str = send_welcome_email.delay(42, celery_enabled, curr_user.username)
        except OperationalError:
            logger.exception("Could not queue Celery test task; running synchronously")
            return_str = send_welcome_email(42, celery_enabled, curr_user.username)
            TestCeleryEnable.objects.create(my_str="Celery fallback after task", created_by=curr_user)
            return json_success(f"Task queue unavailable; ran the Celery test task synchronously: {return_str}.")
        TestCeleryEnable.objects.create(my_str=f"Celery Enabled After Tasks", created_by=curr_user)
        return json_success(f"Celery test task queued: {return_str}. Check the worker logs for completion.")
    else:
        TestCeleryEnable.objects.create(my_str=f"Celery Disabled Before Task", created_by=curr_user)
        return_str = send_welcome_email(42, celery_enabled, curr_user.username)
        TestCeleryEnable.objects.create(my_str=f"Celery Disabled After Task", created_by=curr_user)
        return json_error(f"Celery Disabled {return_str}.")
