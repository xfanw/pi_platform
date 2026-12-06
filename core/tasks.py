import time

from celery import shared_task


@shared_task(name="core.test_celery_url.send_welcome_email")
def send_welcome_email(user_id):
    time.sleep(10)
    return f"Email sent to user {user_id}"
