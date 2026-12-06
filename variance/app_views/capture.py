import logging

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import DatabaseError, connection, transaction
from django.db.models.functions import Abs
from django.http import FileResponse
from django.views.decorators.http import require_POST

from audit.models import AuditCorrection, AuditPlan
from core._imports_for_views import *
from core.context_processors import get_basic_info
from core.models import PIFileSystem
from count.models import CountIntakeException, CountRecord
from cycles.models import PICycle
from site_setting.system_setting.sys_settings import SysSet
from variance.app_functions.report import get_live_var_context
from variance.app_functions.excel_export import capture_export_excel_bytes
from variance.app_functions.variance import exclude_excluded_parts

from variance.models import CycleVariance, CaptureCountRecord, CaptureVarianceLine, PICapture
from variance.app_functions.capture_snapshot import create_capture_details, stage_capture_details
from variance.tasks import build_capture_details
from kombu.exceptions import OperationalError

PERMISSION = "5-Day Update.Capture History"
logger = logging.getLogger(__name__)


@login_required
def capture_view(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view capture history. {msg}"))
        return redirect("core:home")

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_manage"] = can_manage

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["is_closed"] = True
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return render(request, "variance/capture.html", context)
    context["cycle_ref"] = active_cycle

    context["one_time_generated"] = list(
        PICapture.objects.filter(cycle=active_cycle).exclude(capture_type="CHECKPOINT").values_list("capture_type", flat=True)
    )

    context["captures"] = (
        PICapture.objects.filter(cycle=active_cycle).select_related("cycle", "captured_by").order_by("-captured_at", "-pk")
    )
    return render(request, "variance/capture.html", context)


@login_required
def capture_create(request):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create capture history. {msg}"))
        return redirect("core:home")
    active_cycle = context["cycle_ref"]

    if not active_cycle:
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return redirect("variance:capture_view")

    if CountIntakeException.objects.filter(cycle=active_cycle, status="Pending").exists():
        messages.error(
            request,
            mark_safe(
                "There are unresolved count intake exceptions for this cycle. <br><br>GO TO: <a href='/count/pending_station'>Count: Pending Station</a> to resolve pending records."
            ),
        )
        return redirect("variance:capture_view")

    if AuditCorrection.objects.filter(plan__cycle=active_cycle, status="Submitted").exists():
        messages.error(
            request,
            mark_safe(
                "There are unresolved audit corrections for this cycle. <br><br>GO TO: <a href='/audit/audit_correction'>Audit Corrections</a> to resolve pending records. "
            ),
        )
        return redirect("variance:capture_view")

    capture_type = request.POST.get("capture_type")
    name = request.POST.get("name", "").strip()
    note = request.POST.get("note", "").strip()
    if not name or not capture_type:
        messages.error(request, "Name and capture type are required.")
        return redirect("variance:capture_view")
    existing_capture = PICapture.objects.filter(cycle=active_cycle, name=name).first()
    if existing_capture:
        messages.warning(request, f"A capture record already exists for this cycle and name: {name}.")
        return redirect("variance:capture_view")

    if capture_type != "CHECKPOINT":
        existing_capture = PICapture.objects.filter(cycle=active_cycle, capture_type=capture_type).first()
        if existing_capture:
            messages.warning(request, f"A capture record already exists for this cycle and capture type: {capture_type}.")
            return redirect("variance:capture_view")

    if capture_type == "FIVE_DAY_FINAL":
        existing_capture = PICapture.objects.filter(cycle=active_cycle, capture_type="BASELINE", processing_status="COMPLETE").first()
        if not existing_capture:
            messages.warning(
                request, "A FIVE_DAY_FINAL capture record cannot be created without an existing BASELINE capture for this cycle."
            )
            return redirect("variance:capture_view")

    if capture_type in ["BASELINE", "FIVE_DAY_FINAL"]:
        audit_plans = AuditPlan.objects.filter(cycle=active_cycle)
        if not audit_plans.exists():
            messages.error(
                request,
                mark_safe(
                    "No audit plans for this cycle. <br><br>GO TO: <a href='/audit/audit_planning'>Audit Plans</a> to resolve pending records."
                ),
            )
            return redirect("variance:capture_view")

        elif audit_plans.exclude(status="Submitted").exists():
            messages.error(
                request,
                mark_safe(
                    "All Audit Plans must have result submitted. <br><br>GO TO: <a href='/audit/audit_planning'>Audit Plans</a> to resolve pending records."
                ),
            )
            return redirect("variance:capture_view")

    use_celery = SysSet().get_val("USE_CELERY")
    try:
        with transaction.atomic():
            if use_celery:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            capture = _create_capture(active_cycle, plant, curr_user, capture_type, name, note, curr_time, use_celery)
    except DatabaseError:
        logger.exception("Failed to create capture for cycle %s", active_cycle.pk)
        messages.error(request, "Capture could not be created; no changes were saved. Check the server logs for details.")
        return redirect("variance:capture_view")
    except (ValueError, ArithmeticError) as exc:
        logger.exception("Invalid source data while creating capture for cycle %s", active_cycle.pk)
        messages.error(request, f"Capture could not be created; no changes were saved. {clean_errors(exc)}")
        return redirect("variance:capture_view")

    if use_celery:
        try:
            build_capture_details.delay(capture.pk)
        except OperationalError:
            PICapture.objects.filter(pk=capture.pk, processing_status="PENDING").update(processing_status="FAILED")
            logger.exception("Could not queue capture %s", capture.pk)
            messages.error(request, "Capture was saved but could not be queued. Retry it from Capture History.")
            return redirect("variance:capture_view")
        messages.warning(
            request, "Capture is processing in the background. Please allow about 2 minutes and refresh to check its status."
        )
    else:
        messages.success(request, "Capture record created successfully.")
    return redirect("variance:capture_view")


def _create_capture(active_cycle, plant, curr_user, capture_type, name, note, curr_time, use_celery):
    curr_var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=active_cycle, plant=plant))
    var_constant = get_live_var_context(curr_var_set)
    part_count = curr_var_set.values("part_id").distinct().count()
    count_record_set = exclude_excluded_parts(CountRecord.objects.filter(cycle=active_cycle))

    pi_capture_ref = PICapture.objects.create(
        cycle=active_cycle,
        capture_type=capture_type,
        captured_by=curr_user,
        name=name,
        note=note,
        captured_at=curr_time,
        tk_book_value=var_constant["tk_book_value"],
        tk_book_quantity=var_constant["tk_book_quantity"],
        tk_count_value=var_constant["tk_count_value"],
        tk_count_quantity=var_constant["tk_count_quantity"],
        tk_variance_value=var_constant["tk_net_val"],
        tk_variance_accuracy=var_constant["tk_net_acc"],
        tk_absolute_variance=var_constant["tk_abs_val"],
        tk_absolute_variance_accuracy=var_constant["tk_abs_acc"],
        cs_line_count=var_constant["cs_line_count"],
        cs_average_pn_quantity_accuracy=var_constant["cs_avg_acc"],
        cs_absolute_quantity_variance=var_constant["cs_abs_qty"],
        part_count=part_count,
        variance_line_count=curr_var_set.count(),
        count_record_count=count_record_set.count(),
        processing_status="PENDING" if use_celery else "COMPLETE",
    )
    if use_celery:
        stage_capture_details(pi_capture_ref, curr_var_set, count_record_set)
    else:
        create_capture_details(pi_capture_ref, curr_var_set, count_record_set)
    return pi_capture_ref


@login_required
@require_POST
def capture_retry(request, capture_id):
    plant = get_basic_info(request)["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")
    can_manage, msg = check_permission(request.user, plant, PERMISSION, True)
    if not can_manage:
        messages.error(request, mark_safe(f"You do NOT have permission to retry captures. {msg}"))
        return redirect("variance:capture_view")

    capture = PICapture.objects.filter(pk=capture_id, cycle__plant=plant).first()
    if not capture or capture.processing_status == "COMPLETE":
        messages.error(request, "Capture not found or already complete.")
        return redirect("variance:capture_view")
    PICapture.objects.filter(pk=capture.pk, processing_status="FAILED").update(processing_status="PENDING")
    if SysSet().get_val("USE_CELERY"):
        try:
            build_capture_details.delay(capture.pk)
        except OperationalError:
            PICapture.objects.filter(pk=capture.pk, processing_status="PENDING").update(processing_status="FAILED")
            logger.exception("Could not queue capture retry %s", capture.pk)
            messages.error(request, "Capture could not be queued. Check the broker and retry.")
            return redirect("variance:capture_view")
        messages.error(request, "Capture processing was queued. Please allow about 2 minutes and refresh to check its status.")
    else:
        try:
            build_capture_details(capture.pk)
        except (DatabaseError, ValueError, ArithmeticError):
            messages.error(request, "Capture processing failed. Check the server logs before retrying.")
            return redirect("variance:capture_view")
        if not PICapture.objects.filter(pk=capture.pk, processing_status="COMPLETE").exists():
            messages.error(request, "Capture processing did not complete. Check the server logs before retrying.")
            return redirect("variance:capture_view")
        messages.success(request, "Capture processing completed successfully.")
    return redirect("variance:capture_view")


@login_required
def capture_detail(request, capture_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view capture history. {msg}"))
        return redirect("core:home")

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_manage"] = can_manage

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["is_closed"] = True
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return render(request, "variance/capture.html", context)
    context["cycle_ref"] = active_cycle

    capture = PICapture.objects.filter(pk=capture_id, cycle__plant=plant, processing_status="COMPLETE").first()
    if not capture:
        messages.error(request, "Capture record not found.")
        return redirect("variance:capture_view")

    context["capture"] = capture
    context["variance_lines"] = CaptureVarianceLine.objects.filter(capture=capture).annotate(
        variance_value_abs=Abs("variance_value"), variance_quantity_abs=Abs("variance_quantity")
    )
    context["count_records"] = CaptureCountRecord.objects.filter(capture=capture)
    return render(request, "variance/capture_detail.html", context)


@login_required
def capture_download(request, capture_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return json_error("No Plant is available in your approved scope.")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        return json_error(f"You do NOT have permission to view capture history. {msg}")

    if not PICapture.objects.filter(pk=capture_id, cycle__plant=plant, processing_status="COMPLETE").exists():
        return json_error("Capture not found or still processing.")

    storage = FileSystemStorage()
    generated_path = None
    try:
        with transaction.atomic():
            capture = (
                PICapture.objects.select_for_update(of=("self",))
                .filter(pk=capture_id, cycle__plant=plant)
                .select_related("cycle__plant", "captured_by")
                .first()
            )
            if not capture:
                return json_error("Capture record not found.")

            if capture.file_record_id:
                file_record = capture.file_record
            else:
                workbook = ContentFile(capture_export_excel_bytes(capture), name=f"capture_{capture.pk}.xlsx")
                file_record = PIFileSystem.save_files(workbook, curr_user.get_username(), "Capture")
                generated_path = f"Capture/{file_record.file_dict}/{file_record.file_name}"
                PICapture.objects.filter(pk=capture.pk).update(file_record=file_record)
    except (DatabaseError, OSError):
        if generated_path:
            try:
                storage.delete(generated_path)
            except OSError:
                logger.exception("Could not remove incomplete capture export for capture %s", capture_id)
        logger.exception("Could not save capture export for capture %s", capture_id)
        return json_error("Capture export could not be saved. Check the server logs for details.")

    file_path = f"Capture/{file_record.file_dict}/{file_record.file_name}"
    try:
        file = storage.open(file_path, "rb")
    except OSError:
        logger.exception("Could not open saved capture export for capture %s", capture_id)
        return json_error("Saved capture export could not be opened. Check the server logs for details.")
    filename = f"{plant.code}_Capture_{capture.name}_{capture.capture_type}.xlsx".replace(" ", "_")
    return FileResponse(file, as_attachment=True, filename=filename)


@login_required
def capture_compare(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view capture history. {msg}"))
        return redirect("core:home")

    left_id = request.GET.get("left", "")
    right_id = request.GET.get("right", "")
    if not left_id or not right_id:
        messages.error(request, "Select two valid captures to compare.")
        return redirect("variance:capture_view")

    if left_id == right_id:
        messages.error(request, "Select two different captures to compare.")
        return redirect("variance:capture_view")

    captures = PICapture.objects.filter(pk__in=[left_id, right_id], cycle__plant=plant, processing_status="COMPLETE").select_related(
        "cycle__plant"
    )
    captures_by_id = {capture.pk: capture for capture in captures}
    left_capture = captures_by_id.get(int(left_id))
    right_capture = captures_by_id.get(int(right_id))
    if not left_capture or not right_capture:
        messages.error(request, "One or both captures not found.")
        return redirect("variance:capture_view")

    if right_capture.captured_at <= left_capture.captured_at:
        messages.error(request, "The later capture must be created after the earlier capture.")
        return redirect("variance:capture_view")

    context["left_capture"] = left_capture
    context["right_capture"] = right_capture
    context["left_summary"] = left_capture
    context["right_summary"] = right_capture

    lines_by_capture = {left_capture.pk: {}, right_capture.pk: {}}
    lines = CaptureVarianceLine.objects.filter(capture_id__in=lines_by_capture).values(
        "capture_id", "part_number", "description", "sap_location", "inventory_type", "variance_quantity", "variance_value"
    )
    for line in lines:
        lines_by_capture[line["capture_id"]][(line["part_number"], line["sap_location"])] = line

    earlier = lines_by_capture[left_capture.pk]
    later = lines_by_capture[right_capture.pk]
    rows = []
    for key in sorted(earlier.keys() | later.keys()):
        before = earlier.get(key)
        after = later.get(key)
        line = after if after is not None else before
        rows.append(
            {
                "part_number": line["part_number"],
                "description": line["description"],
                "sap_location": line["sap_location"],
                "inventory_type": line["inventory_type"],
                "before_qty": before["variance_quantity"] if before is not None else None,
                "before_qty_abs": abs(before["variance_quantity"]) if before is not None else None,
                "after_qty": after["variance_quantity"] if after is not None else None,
                "after_qty_abs": abs(after["variance_quantity"]) if after is not None else None,
                "qty_change": (
                    after["variance_quantity"] - before["variance_quantity"] if before is not None and after is not None else None
                ),
                "qty_change_abs": (
                    abs(after["variance_quantity"] - before["variance_quantity"]) if before is not None and after is not None else None
                ),
                "before_value": before["variance_value"] if before is not None else None,
                "before_value_abs": abs(before["variance_value"]) if before is not None else None,
                "after_value": after["variance_value"] if after is not None else None,
                "after_value_abs": abs(after["variance_value"]) if after is not None else None,
                "value_change": (
                    after["variance_value"] - before["variance_value"] if before is not None and after is not None else None
                ),
                "value_change_abs": (
                    abs(after["variance_value"] - before["variance_value"]) if before is not None and after is not None else None
                ),
            }
        )
    context["rows"] = rows
    return render(request, "variance/capture_compare.html", context)
