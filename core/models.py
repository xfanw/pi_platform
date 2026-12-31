from django.db import models
from django.contrib.auth.models import User
from django.core.files.storage import FileSystemStorage
from datetime import datetime


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="%(app_label)s_%(class)s_created",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="%(app_label)s_%(class)s_updated",
    )

    class Meta:
        abstract = True


class ActiveModel(TimeStampedModel):
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True


class Module(ActiveModel):
    module_name = models.CharField(max_length=100)
    module_sequence = models.IntegerField(default=1)
    display = models.BooleanField(default=True)


class Application(ActiveModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE)
    app_name = models.CharField(max_length=100, unique=True)
    app_sequence = models.IntegerField(default=1)
    app_url = models.CharField(null=True, blank=True, max_length=200)
    display = models.BooleanField(default=True)
    disable_auth = models.BooleanField(default=False)
    display_name = models.CharField(max_length=127, default="")


class PIFileSystem(models.Model):
    """Save File to File System and keep a record
    For File System to work on Server, read git.ci file sed part
    :( This model is not worked as initial design, so the model name is not good at all
    """

    user = models.CharField(max_length=255)
    file_dict = models.CharField(max_length=255)
    file_name = models.CharField(max_length=255)
    original_file_name = models.CharField(max_length=255)
    file_type = models.CharField(max_length=127, null=True, blank=True)

    @staticmethod
    def save_files(uploaded_file, user_name, upload_file_type, prefix=None):

        file_name_list = uploaded_file.name.replace(" ", "_").split(".")
        file_type = file_name_list.pop()

        curr_date = datetime.now()
        date_str = curr_date.strftime("%Y_%m_%d")
        datetime_str = datetime.now().strftime("%H%M%S")

        file_name_list.append(datetime_str)

        if prefix:
            file_name_list.insert(0, prefix)

        new_file_name = "_".join(file_name_list)
        new_file_name += f".{file_type}"

        fs = FileSystemStorage()
        saved_path = fs.save(f"{upload_file_type}/{date_str}/{new_file_name}", uploaded_file)

        # fileurl = fs.url(file_with_new_name)
        curr_file = PIFileSystem(
            file_name=saved_path.rsplit("/", 1)[-1],
            user=user_name,
            file_dict=date_str,
            file_type=(f"{prefix}_{upload_file_type}" if prefix else upload_file_type)[:20],
            original_file_name=uploaded_file.name,
        )

        try:
            curr_file.save()
        except Exception:
            fs.delete(saved_path)
            raise
        return curr_file


class FileRecordModel(models.Model):
    """Links a record to the stored original upload it was created from."""

    file_record = models.ForeignKey(
        PIFileSystem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_records",
    )

    class Meta:
        abstract = True


class UploadBatchModel(FileRecordModel, TimeStampedModel):
    """Base for upload preview batches."""

    class Meta:
        abstract = True


class TestCeleryEnable(TimeStampedModel):
    my_str = models.CharField(max_length=255)


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    last_plant = models.CharField(max_length=80, null=True, blank=True)
    password_changed = models.BooleanField(default=False)
    pending_approval = models.BooleanField(default=False)
