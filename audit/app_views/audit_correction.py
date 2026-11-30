from audit.models import AuditPlan, AuditCorrection
from core._imports_for_views import *

PERMISSION = "Setting.PI Cycles"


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
        messages.error(request, mark_safe(f"You do NOT have permission to input audit data. {msg}"))
        return redirect("core:home")

    may_manage, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage"] = may_manage

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "audit/audit_plan.html", context)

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
    # Implement the logic for accepting an audit correction
    pass


@login_required
def audit_reject(request, correction_id):
    # Implement the logic for rejecting an audit correction
    pass
