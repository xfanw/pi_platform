import logging
import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.storage import FileSystemStorage
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_safe

from access_control.app_functions import check_permission
from access_control.models import RoleApp
from core.context_processors import get_basic_info
from core.models import PIFileSystem
from site_setting.models import Plant
from training.models import TrainingDocs

logger = logging.getLogger(__name__)
PERMISSION = "Training"
MAX_TRAINING_FILE_BYTES = 500 * 1024 * 1024
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm", ".avi"}
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".jpg", ".jpeg", ".png", ".gif", ".webp"}
OFFICE_CONTENTS = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}
VIDEO_CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
}
DOCUMENT_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


class _FileRange:
    def __init__(self, file, length):
        self.file = file
        self.remaining = length

    def __iter__(self):
        while self.remaining:
            data = self.file.read(min(self.remaining, 64 * 1024))
            if not data:
                break
            self.remaining -= len(data)
            yield data

    def close(self):
        self.file.close()


def _validate_training_file(uploaded_file, file_type):
    extension = Path(uploaded_file.name).suffix.lower()
    allowed = VIDEO_EXTENSIONS if file_type == "Video" else DOCUMENT_EXTENSIONS if file_type == "Document" else set()
    if extension not in allowed:
        raise ValueError("Choose a supported file for the selected type.")
    if len(uploaded_file.name) > 200:
        raise ValueError("The file name cannot exceed 200 characters.")
    if not uploaded_file.size:
        raise ValueError("The file is empty.")
    if uploaded_file.size > MAX_TRAINING_FILE_BYTES:
        raise ValueError("The file cannot exceed 500 MB.")

    try:
        header = uploaded_file.read(16)
        if extension in OFFICE_CONTENTS:
            try:
                with ZipFile(uploaded_file) as archive:
                    valid = OFFICE_CONTENTS[extension] in archive.namelist()
            except BadZipFile:
                valid = False
        elif extension in {".mp4", ".m4v", ".mov"}:
            valid = header[4:8] == b"ftyp"
        elif extension == ".webm":
            valid = header.startswith(b"\x1a\x45\xdf\xa3")
        elif extension == ".avi":
            valid = header.startswith(b"RIFF") and header[8:12] == b"AVI "
        elif extension == ".pdf":
            valid = header.startswith(b"%PDF-")
        elif extension in {".jpg", ".jpeg"}:
            valid = header.startswith(b"\xff\xd8\xff")
        elif extension == ".png":
            valid = header.startswith(b"\x89PNG\r\n\x1a\n")
        elif extension == ".gif":
            valid = header.startswith((b"GIF87a", b"GIF89a"))
        else:
            valid = header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    finally:
        uploaded_file.seek(0)
    if not valid:
        raise ValueError("The file contents do not match its format.")


def _editable_plants(request, context):
    return [plant for plant in context["portal_plants"] if check_permission(request.user, plant, PERMISSION, True)[0]]


def _training_context(request, context, create_values=None, create_errors=None):
    can_manage, _ = check_permission(request.user, context["plant_ref"], PERMISSION, True)
    editable_plants = _editable_plants(request, context) if can_manage else []
    editable_categories = (
        RoleApp.objects.exclude(group_name__isnull=True)
        .exclude(group_name__in=["", "All"])
        .order_by("group_name")
        .values_list("group_name", flat=True)
        .distinct()
    )
    materials = TrainingDocs.objects.select_related("plant", "file_record", "created_by", "updated_by")
    filters = {
        "plant": request.GET.get("plant", "").strip(),
        "category": request.GET.get("category", "").strip(),
        "type": request.GET.get("type", "").strip(),
        "tags": request.GET.get("tags", "").strip(),
    }
    context["training_plants"] = Plant.objects.all().order_by("code")
    if filters["plant"] == "All":
        materials = materials.filter(plant__isnull=True)
    elif filters["plant"]:
        materials = materials.filter(Q(plant_id=filters["plant"])) if filters["plant"].isdigit() else materials.none()
    if filters["category"]:
        materials = materials.filter(Q(category_name=filters["category"]))
    if filters["type"]:
        materials = materials.filter(file_type=filters["type"])
    if filters["tags"]:
        materials = materials.filter(
            Q(tags__icontains=filters["tags"]) | Q(title__icontains=filters["tags"]) | Q(description__icontains=filters["tags"])
        )
    context.update(
        can_manage=can_manage,
        filters=filters,
        materials=materials.order_by("-created_at", "-pk"),
        editable_plants=editable_plants,
        editable_categories=editable_categories,
        create_values=create_values,
        create_errors=create_errors or [],
    )
    return context


def _authorized_context(request, editable=False):
    context = get_basic_info(request)
    plant = context.get("plant_ref")
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return None
    can_act, _ = check_permission(request.user, plant, PERMISSION, editable)
    if not can_act:
        messages.error(request, "You do not have permission to access training materials.")
        return None
    return context


@login_required
def training_view(request):
    context = _authorized_context(request)
    if not context:
        return redirect("core:home")
    return render(request, "training/training_view.html", _training_context(request, context))


@login_required
@require_POST
def training_create(request):
    context = _authorized_context(request, editable=True)
    if not context:
        return redirect("core:home")
    values = {name: request.POST.get(name, "").strip() for name in ("title", "plant", "category", "file_type", "tags", "description")}
    errors = []
    for name, label, max_length in (("title", "Title", 255), ("category", "Category", 64)):
        if not values[name]:
            errors.append(f"{label} is required.")
        elif len(values[name]) > max_length:
            errors.append(f"{label} cannot exceed {max_length} characters.")
    if len(values["tags"]) > 255:
        errors.append("Tags cannot exceed 255 characters.")
    selected_plant = None
    if values["plant"] != "All":
        selected_plant = next((plant for plant in _editable_plants(request, context) if str(plant.pk) == values["plant"]), None)
        if not selected_plant:
            errors.append("Select a plant where you can manage training.")
    if values["file_type"] not in {"Video", "Document"}:
        errors.append("Select Video or Document.")
    uploaded_file = request.FILES.get("file")
    if not uploaded_file:
        errors.append("Choose a file.")
    elif values["file_type"] in {"Video", "Document"}:
        try:
            _validate_training_file(uploaded_file, values["file_type"])
        except ValueError as exc:
            errors.append(str(exc))
        except OSError:
            logger.exception("Could not read uploaded training file")
            errors.append("The uploaded file could not be read.")
    if errors:
        return render(request, "training/training_view.html", _training_context(request, context, values, errors), status=400)

    stored_path = None
    storage = FileSystemStorage()
    try:
        with transaction.atomic():
            file_record = PIFileSystem.save_files(uploaded_file, request.user.get_username(), "Training")
            stored_path = f"Training/{file_record.file_dict}/{file_record.file_name}"
            TrainingDocs.objects.create(
                title=values["title"],
                plant=selected_plant,
                category_name=values["category"],
                file_type=values["file_type"],
                tags=values["tags"],
                description=values["description"],
                size_bytes=uploaded_file.size,
                file_record=file_record,
                created_by=request.user,
                updated_by=request.user,
            )
    except (DatabaseError, OSError):
        if stored_path:
            try:
                storage.delete(stored_path)
            except OSError:
                logger.exception("Could not remove incomplete training upload")
        logger.exception("Could not save training material")
        messages.error(request, "The training material could not be saved. Check the server logs for details.")
        return redirect("training:training_view")

    messages.success(request, "Training material created successfully.")
    return redirect("training:training_view")


@login_required
def training_download(request, training_id):
    context = _authorized_context(request)
    if not context:
        return redirect("core:home")
    material = get_object_or_404(TrainingDocs.objects.select_related("file_record"), pk=training_id)
    if not material.file_record:
        raise Http404("Training file not found.")
    file_record = material.file_record
    try:
        file = FileSystemStorage().open(f"Training/{file_record.file_dict}/{file_record.file_name}", "rb")
    except OSError:
        logger.exception("Could not open training file for material %s", training_id)
        raise Http404("Training file could not be opened.")
    response = FileResponse(file, as_attachment=True, filename=file_record.original_file_name, content_type="application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_safe
def training_preview(request, training_id):
    if not _authorized_context(request):
        return HttpResponseForbidden("You do not have permission to view training materials.")
    material = get_object_or_404(TrainingDocs.objects.select_related("file_record"), pk=training_id)
    if not material.file_record or material.file_type == "Video":
        raise Http404("Training document not found.")
    file_record = material.file_record
    content_type = DOCUMENT_CONTENT_TYPES.get(Path(file_record.original_file_name).suffix.lower())
    if not content_type:
        return HttpResponse("This file format cannot be previewed.", status=415, content_type="text/plain")
    try:
        file = FileSystemStorage().open(f"Training/{file_record.file_dict}/{file_record.file_name}", "rb")
    except OSError:
        logger.exception("Could not open training document for material %s", training_id)
        raise Http404("Training document could not be opened.")
    response = FileResponse(file, filename=file_record.original_file_name, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_safe
def training_video(request, training_id):
    if not _authorized_context(request):
        return HttpResponseForbidden("You do not have permission to view training materials.")
    material = get_object_or_404(TrainingDocs.objects.select_related("file_record"), pk=training_id, file_type="Video")
    if not material.file_record:
        raise Http404("Training video not found.")
    file_record = material.file_record
    content_type = VIDEO_CONTENT_TYPES.get(Path(file_record.original_file_name).suffix.lower())
    if not content_type:
        raise Http404("Unsupported video format.")
    file = None
    try:
        file = FileSystemStorage().open(f"Training/{file_record.file_dict}/{file_record.file_name}", "rb")
        file.seek(0, 2)
        size = file.tell()
        file.seek(0)
    except OSError:
        if file:
            file.close()
        logger.exception("Could not open training video for material %s", training_id)
        raise Http404("Training video could not be opened.")

    range_header = request.headers.get("Range", "")
    match = re.fullmatch(r"bytes=([0-9]{0,19})-([0-9]{0,19})", range_header)
    if match and (match.group(1) or match.group(2)):
        if match.group(1):
            start = int(match.group(1))
            end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
        else:
            suffix_length = int(match.group(2))
            start = max(size - suffix_length, 0)
            end = size - 1
        if start >= size or start > end:
            file.close()
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{size}"
            return response
        file.seek(start)
        length = end - start + 1
        response = StreamingHttpResponse(_FileRange(file, length), status=206, content_type=content_type)
        response["Content-Length"] = str(length)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        response = FileResponse(file, content_type=content_type)
    response["Accept-Ranges"] = "bytes"
    response["X-Content-Type-Options"] = "nosniff"
    return response
