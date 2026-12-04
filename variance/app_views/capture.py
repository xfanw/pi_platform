from django.db.models.functions import Abs

from audit.models import AuditCorrection, AuditPlan
from core._imports_for_views import *
from core.app_functions import http_excel
from core.context_processors import get_basic_info
from count.models import CountIntakeException, CountRecord
from cycles.models import PICycle
from variance.app_functions.report import get_live_var_context
from variance.app_functions.excel_export import capture_export_excel_bytes
from variance.app_functions.variance import exclude_excluded_parts

from variance.models import CycleVariance, CaptureCountRecord, CaptureVarianceLine, PICapture

PERMISSION = "5-Day Update.Capture History"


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

    context["captures"] = PICapture.objects.filter(cycle=active_cycle).select_related("cycle", "captured_by").order_by("-captured_at")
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
    name = request.POST.get("name").strip()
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
        existing_capture = PICapture.objects.filter(cycle=active_cycle, capture_type="BASELINE").first()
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
    )

    capture_variance = []
    for item in curr_var_set:
        capture_variance.append(
            CaptureVarianceLine(
                capture=pi_capture_ref,
                variance=item,
                source_part=item.part,
                source_sap_location=item.sap_location,
                part_number=item.part.part_number,
                description=item.part.description,
                business_unit=item.part.business_unit,
                sap_location=item.sap_code,
                inventory_type=item.inventory_type,
                department=item.sap_location.department if item.sap_location else "",
                moving_average_price=item.map_price,
                book_quantity=item.sap_quantity,
                book_value=item.sap_quantity * item.map_price if item.inventory_type == "TK" else 0,
                count_quantity=item.count_quantity,
                count_value=item.count_quantity * item.map_price if item.inventory_type == "TK" else 0,
                variance_quantity=item.variance_quantity,
                variance_value=item.variance_value,
                quantity_accuracy=(
                    abs(min(item.sap_quantity, item.count_quantity)) / max(item.sap_quantity, item.count_quantity) * 100
                    if item.sap_quantity
                    else 0 if item.count_quantity else 100
                ),
                resolution_status=item.status,
                resolution_reason=item.resolutions.first().reason if item.resolutions.exists() else "",
                sap_document_number=(
                    item.post_batch_lines.filter(batch__status="Posted").order_by("-id").first().batch.sap_document_number
                    if item.post_batch_lines.filter(batch__status="Posted").exists()
                    else ""
                ),
            )
        )
    CaptureVarianceLine.objects.bulk_create(capture_variance)
    capture_count_records = []
    for item in count_record_set:
        capture_count_records.append(
            CaptureCountRecord(
                capture=pi_capture_ref,
                source_count_record=item,
                source_part=item.part,
                source_sap_location=item.sap_location,
                source=item.source,
                sap_location=item.sap_location.code,
                physical_location=item.physical_location.name if item.physical_location else "",
                sub_location=item.sub_location.name if item.sub_location else "",
                tag_number=item.tag_number,
                original_part_number=(
                    item.audit_corrections.order_by("-id").first().original_part.part_number
                    if item.audit_corrections.exists()
                    else item.part.part_number
                ),
                effective_part_number=item.part.part_number,
                description=item.part.description,
                original_quantity=item.initial_quantity,
                effective_quantity=item.quantity,
                counter_name=item.counter_name,
                entered_by=item.entered_by,
                entered_at=item.entered_at,
                accepted_at=item.accepted_at,
                has_applied_correction=item.audit_corrections.exists(),
            )
        )
    CaptureCountRecord.objects.bulk_create(capture_count_records)

    messages.success(request, "Capture record created successfully.")
    return redirect("variance:capture_view")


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

    capture = PICapture.objects.filter(pk=capture_id).first()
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

    capture = PICapture.objects.filter(pk=capture_id, cycle__plant=plant).select_related("cycle__plant", "captured_by").first()
    if not capture:
        return json_error("Capture record not found.")
    return http_excel(capture_export_excel_bytes(capture), f"{plant.code}_Capture_{capture.name}_{capture.capture_type}")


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

    captures = PICapture.objects.filter(pk__in=[left_id, right_id], cycle__plant=plant).select_related("cycle__plant")
    captures_by_id = {capture.pk: capture for capture in captures}
    left_capture = captures_by_id.get(int(left_id))
    right_capture = captures_by_id.get(int(right_id))
    if not left_capture or not right_capture:
        messages.error(request, "One or both captures not found.")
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
