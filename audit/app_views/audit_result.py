from django.db.models.aggregates import Count, Max
from django.db.models import Exists, OuterRef
from django.db import transaction

from audit.app_functions.exclusions import eligible_audit_candidates, eligible_audit_records
from audit.models import AuditCandidate, AuditCorrection, AuditPlan, AuditRecord
from core._imports_for_views import *
from cycles.app_models.inventory_models import PartMaster

PERMISSION = "Audit.Audit Planning"


@login_required
def audit_result(request, plan_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage
    audit_plan = AuditPlan.objects.filter(id=plan_id).first()
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect("audit:audit_planning")
    if audit_plan.status == "Finalized":
        audit_plan.status = "In Progress"
        audit_plan.save()
    context["plan"] = audit_plan
    selected_records = eligible_audit_records(AuditRecord.objects.filter(plan=audit_plan, selected=True))
    counts = selected_records.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(result_status="Pending")),
        correct=Count("id", filter=Q(result_status="Correct")),
        error=Count("id", filter=Q(result_status="Error")),
    )
    context["pending_count"] = counts["pending"]
    context["total_count"] = counts["total"]
    context["completed_count"] = context["total_count"] - context["pending_count"]
    context["completed_rate"] = (context["completed_count"]) / context["total_count"] * 100 if context["total_count"] > 0 else 0
    context["correct_count"] = counts["correct"]
    context["error_count"] = counts["error"]
    context["audit_accuracy"] = context["correct_count"] / context["completed_count"] * 100 if context["completed_count"] > 0 else 0

    page = request.GET.get("page", "1")
    auditor_number = request.GET.get("auditor_number", "1")
    status_filter = request.GET.get("status", "")
    search = request.GET.get("search", "")
    page_auditor = request.GET.get("page_auditor", "")
    if "--" in page_auditor:
        page, auditor_number = page_auditor.split("--")
    context["selected_page"] = page
    context["selected_auditor_number"] = auditor_number
    context["status_filter"] = status_filter
    context["search"] = search
    audit_set = selected_records.filter(page_number=page, auditor_number=auditor_number).order_by("id")
    if may_manage and audit_plan.status != "Submitted":
        locked_corrections = AuditCorrection.objects.filter(
            audit_record_id=OuterRef("pk"), status__in=["Approved", "Applied", "Rejected"]
        )
        audit_set = audit_set.annotate(is_editable=~Exists(locked_corrections))
    if status_filter:
        audit_set = audit_set.filter(result_status=status_filter)
    if search:
        audit_set = audit_set.filter(
            Q(part_number_snapshot__icontains=search)
            | Q(tag_number_snapshot__icontains=search)
            | Q(physical_location_snapshot__icontains=search)
            | Q(sub_location_snapshot__icontains=search)
        )

    context["audit_records"] = audit_set
    page_set = (
        selected_records.values("page_number", "auditor_number")
        .annotate(
            complete=Count("id", filter=~Q(result_status="Pending")),
            total=Count("id"),
            errors=Count("id", filter=Q(result_status="Error")),
            any_auditor_name=Max("auditor_name"),
        )
        .order_by(
            "auditor_number",
            "page_number",
        )
    )
    context["page_set"] = page_set
    return render(request, "audit/audit_results.html", context)


@login_required
def audit_result_error(request, item_id):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    audit_record = eligible_audit_records(AuditRecord.objects.filter(id=item_id)).first()
    if not audit_record:
        messages.error(request, "Audit Record not found.")
        return redirect("audit:audit_planning")

    audit_plan = audit_record.plan
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect("audit:audit_result", plan_id=audit_plan.id)

    post_data = request.GET
    error_type = post_data.get("error_type", "")
    corrected_part_number = post_data.get("corrected_part_number", "").strip().upper()
    corrected_count = post_data.get("corrected_count", "0").strip()
    comment = post_data.get("comment", "").strip()

    if not error_type:
        messages.error(request, "Error Type is required.")
        return redirect(
            f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
        )

    if error_type in ["Wrong Part Number", "Wrong PN and Quantity"]:
        if not corrected_part_number:
            messages.error(request, "Corrected Part Number is required.")
            return redirect(
                f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
            )

    if error_type in ["Wrong Quantity", "Wrong PN and Quantity"]:
        if not corrected_count.isdigit():
            messages.error(request, "Corrected Count must be a number.")
            return redirect(
                f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
            )
        if int(corrected_count) <= 0:
            messages.error(request, "Corrected Count must be greater than zero.")
            return redirect(
                f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
            )

    if not comment:
        messages.error(request, "Comment is required.")
        return redirect(
            f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
        )
    audit_correction = []  # Initialize a list to keep track of corrections
    if error_type in ["Wrong Part Number", "Wrong PN and Quantity"]:
        audit_record.corrected_part = corrected_part_number
        audit_correction.append(f"PN: {audit_record.part_number_snapshot} &rarr; {corrected_part_number}")
    if error_type in ["Wrong Quantity", "Wrong PN and Quantity"]:
        audit_record.audit_quantity = int(corrected_count)
        audit_correction.append(f"Qty: {audit_record.count_quantity_snapshot.normalize():f} &rarr; {corrected_count}")

    audit_record.error_type = error_type
    audit_record.result_comment = comment
    audit_record.correction = audit_correction
    audit_record.auditor_name = curr_user.first_name
    audit_record.updated_by = curr_user
    audit_record.result_status = "Error"
    audit_record.save()

    AuditCorrection.objects.update_or_create(
        audit_record=audit_record,
        defaults={
            "corrected_part": PartMaster.objects.filter(part_number=corrected_part_number).first() if corrected_part_number else None,
            "corrected_part_snapshot": corrected_part_number if corrected_part_number else "",
            "corrected_quantity": int(corrected_count) if corrected_count else None,
            "reason_code": error_type,
            "comment": comment,
            "status": "Submitted",
            "submitted_by": curr_user,
            "submitted_at": curr_time,
            "updated_by": curr_user,
        },
        create_defaults={
            "plan": audit_record.plan,
            "count_record": audit_record.source_count_record,
            "original_part": audit_record.source_count_record.part,
            "audit_record": audit_record,
            "variance": audit_record.variance,
            "reason_code": error_type,
            "comment": comment,
            "status": "Submitted",
            "submitted_by": curr_user,
            "submitted_at": curr_time,
            "created_by": curr_user,
            "updated_by": curr_user,
        },
    )
    messages.success(request, "Audit record updated successfully.")
    return redirect(
        f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
    )


@login_required
def audit_result_correct(request, item_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    audit_record = eligible_audit_records(AuditRecord.objects.filter(id=item_id)).first()
    if not audit_record:
        messages.error(request, "Audit Record not found.")
        return redirect("audit:audit_planning")

    audit_plan = audit_record.plan
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect(
            f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
        )

    if not audit_record.editable:
        messages.error(request, "This count record is locked for auditing.")
        return redirect(
            f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
        )
    audit_record.corrected_part = ""
    audit_record.audit_quantity = None
    audit_record.error_type = ""
    audit_record.result_comment = ""
    audit_record.correction = []
    audit_record.auditor_name = curr_user.first_name
    audit_record.updated_by = curr_user
    audit_record.result_status = "Correct"
    audit_record.save()
    AuditCorrection.objects.filter(audit_record=audit_record).delete()
    messages.success(request, "Audit record updated successfully.")
    return redirect(
        f"/audit/audit_result/{audit_plan.id}?page={audit_record.page_number}&auditor_number={audit_record.auditor_number}"
    )


@login_required
def audit_result_batch(request, plan_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    audit_plan = AuditPlan.objects.filter(id=plan_id).first()
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect("audit:audit_planning")

    page_numbers = request.POST.getlist("page_numbers", [])
    if not page_numbers:
        messages.error(request, "No page numbers are selected.")
        return redirect("audit:audit_result", plan_id=audit_plan.id)

    auditor_name = request.POST.get("auditor_name", "")
    for page_number_auditor in page_numbers:
        page_number, auditor_number = page_number_auditor.split("--")

        eligible_audit_records(
            AuditRecord.objects.filter(
                plan=audit_plan, page_number=page_number, auditor_number=auditor_number, result_status="Pending"
            )
        ).update(result_status="Correct", updated_by=curr_user, auditor_name=auditor_name or curr_user.first_name)

    messages.success(request, "Selected pages updated successfully.")
    return redirect("audit:audit_result", plan_id=audit_plan.id)


@login_required
def audit_result_submit(request, plan_id):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    audit_plan = AuditPlan.objects.filter(id=plan_id).first()
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect("audit:audit_planning")

    if not may_manage:
        messages.error(request, "You do not have permission to submit audit results.")
        return redirect("audit:audit_result", plan_id=audit_plan.id)
    audit_plan = AuditPlan.objects.filter(id=plan_id).first()
    if not audit_plan:
        messages.error(request, "Audit Plan not found.")
        return redirect("audit:audit_planning")
    with transaction.atomic():
        records = AuditRecord.objects.filter(plan=audit_plan)
        eligible_records = eligible_audit_records(records)
        records.exclude(pk__in=eligible_records.values("pk")).update(selected=False)
        candidates = AuditCandidate.objects.filter(plan=audit_plan)
        eligible_candidates = eligible_audit_candidates(candidates)
        candidates.exclude(pk__in=eligible_candidates.values("pk")).update(selected_records=0, coverage_pct=0)
        audit_plan.real_total_count = eligible_records.filter(selected=True).count()
        audit_plan.updated_by = curr_user
        audit_plan.status = "Submitted"
        audit_plan.results_submitted_at = curr_time
        audit_plan.save()
    messages.success(request, "Audit results submitted successfully.")
    return redirect("audit:audit_result", plan_id=audit_plan.id)
