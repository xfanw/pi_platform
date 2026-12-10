import time

from celery import shared_task

from core.models import TestCeleryEnable


@shared_task(name="core.test_celery_url.send_welcome_email")
def send_welcome_email(user_id, celery_enabled, username):
    time.sleep(10)
    TestCeleryEnable.objects.create(my_str=f"I am the task Celery Enabled {celery_enabled} for user {username}")
    return f"Task completed with celery enabled {celery_enabled}"
