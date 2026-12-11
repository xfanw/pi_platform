from audit.models import AuditPlan, AuditCorrection
from core._imports_for_views import *
from count.models import CountIntakeException, CycleTagDetail
from cycles.app_models.inventory_models import PartMaster
from variance.app_functions.variance import delete_variance_count, update_variance_count

PERMISSION = "Audit.Audit Correction"


@login_required
def audit_correction(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view audit corrections. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "audit/audit_correction.html", context)

    audit_plan_set = AuditPlan.objects.filter(cycle=active_cycle)
    if not audit_plan_set.exists():
        return render(request, "audit/audit_correction.html", context)

    audit_correction_set = AuditCorrection.objects.filter(plan__in=audit_plan_set)
    all_count = audit_correction_set.count()
    submitted_count = audit_correction_set.filter(status="Submitted").count()
    applied_count = audit_correction_set.filter(status="Applied").count()
    rejected_count = audit_correction_set.filter(status="Rejected").count()
    context["all_count"] = all_count
    context["submitted_count"] = submitted_count
    context["applied_count"] = applied_count
    context["rejected_count"] = rejected_count

    post_data = request.GET
    status_filter = post_data.get("status", "")
    search = post_data.get("search", "")
    context["status_filter"] = status_filter
    context["search"] = search
    if status_filter:
        audit_correction_set = audit_correction_set.filter(status=status_filter)
    if search:
        audit_correction_set = audit_correction_set.filter(
            Q(plan__name__icontains=search)
            | Q(count_record__part__part_number__icontains=search)
            | Q(count_record__part__description__icontains=search)
            | Q(count_record__sap_location__code__icontains=search)
        )

    context["rows"] = audit_correction_set.order_by("submitted_at")
    return render(request, "audit/audit_correction.html", context)


@login_required
def audit_accept(request, correction_id):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to approve audit corrections. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "audit/audit_plan.html", context)

    audit_corr = AuditCorrection.objects.filter(id=correction_id).first()
    if not audit_corr:
        messages.error(request, "Audit Correction not found.")
        return redirect("audit:audit_correction")

    if audit_corr.status != "Submitted":
        messages.error(request, "Only submitted audit corrections can be approved.")
        return redirect("audit:audit_correction")

    review_comment = request.GET.get("review_comment", "Approved and Applied")
    audit_corr.status = "Applied"
    audit_corr.applied_by = curr_user
    audit_corr.reviewed_by = curr_user
    audit_corr.reviewed_at = curr_time
    audit_corr.effective_at = curr_time
    audit_corr.updated_by = curr_user
    audit_corr.review_comment = review_comment
    audit_corr.save()

    count_record = audit_corr.count_record
    count_record.quantity = audit_corr.corrected_quantity if audit_corr.corrected_quantity else count_record.quantity
    count_record.source += ", Audit Correction"
    count_record.updated_by = curr_user
    count_record.updated_at = curr_time
    count_record.save()

    new_part_number = audit_corr.corrected_part_snapshot
    if new_part_number:
        delete_variance_count(count_record)
        part_ref = PartMaster.objects.filter(cycle=count_record.cycle, part_number=new_part_number).first()
        if part_ref:
            count_record.part = part_ref
            count_record.save()
        else:
            ex_part_ref = CountIntakeException.objects.create(
                cycle=count_record.cycle,
                raw_part_number=new_part_number,
                source="Audit Correction",
                status="Pending",
                tag_number=count_record.tag_number,
                quantity=audit_corr.corrected_quantity if audit_corr.corrected_quantity else count_record.quantity,
                counter_name=curr_user.username,
                sap_location=count_record.sap_location if count_record.sap_location else None,
                physical_location=count_record.physical_location if count_record.physical_location else None,
                sub_location=count_record.sub_location if count_record.sub_location else None,
                created_at=curr_time,
                created_by=curr_user,
                updated_by=curr_user,
            )
            if count_record.tag_number:
                CycleTagDetail.objects.filter(tag_number=count_record.tag_number).update(
                    count_record=None, exception_record=ex_part_ref, is_counted=True, updated_by=curr_user
                )
            count_record.delete()
    update_variance_count(count_record)
    messages.success(request, "Audit Correction has been approved and applied.")
    return redirect("audit:audit_correction")


@login_required
def audit_reject(request, correction_id):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to reject audit corrections. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "audit/audit_plan.html", context)

    audit_corr = AuditCorrection.objects.filter(id=correction_id).first()
    if not audit_corr:
        messages.error(request, "Audit Correction not found.")
        return redirect("audit:audit_correction")

    if audit_corr.status != "Submitted":
        messages.error(request, "Only submitted audit corrections can be rejected.")
        return redirect("audit:audit_correction")

    post_data = request.GET
    review_comment = post_data.get("review_comment", "").strip()
    if not review_comment:
        messages.error(request, "Review comment is required for rejection.")
        return redirect("audit:audit_correction")

    audit_corr.status = "Rejected"
    audit_corr.reviewed_by = curr_user
    audit_corr.reviewed_at = curr_time
    audit_corr.updated_by = curr_user
    audit_corr.review_comment = review_comment
    audit_corr.save()
    messages.success(request, "Audit Correction has been rejected.")
    return redirect("audit:audit_correction")
