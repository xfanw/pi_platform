from django.db.models.aggregates import Count
from django.db.models import FloatField

from audit.models import AuditPlan, AuditRecord
from core._imports_for_views import *

PERMISSION = "Audit.Audit Accuracy"


@login_required
def audit_accuracy(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view audit accuracy. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "audit/audit_plan.html", context)

    audit_plan_set = AuditPlan.objects.filter(cycle=active_cycle)
    if not audit_plan_set.exists():
        return render(request, "audit/audit_accuracy.html", context)
    combined_set = AuditRecord.objects.filter(plan__in=audit_plan_set, selected=True)
    context["combined_total"] = combined_set.count()
    context["combined_correct"] = combined_set.filter(result_status="Correct").count()
    context["combined_errors"] = combined_set.filter(result_status="Error").count()
    context["combined_record_accuracy"] = (
        context["combined_correct"] / (context["combined_correct"] + context["combined_errors"]) * 100
        if (context["combined_correct"] + context["combined_errors"]) > 0
        else None
    )

    rows = (
        AuditRecord.objects.filter(plan__in=audit_plan_set, selected=True)
        .values("plan")
        .annotate(
            plan_name=F("plan__name"),
            plan_ownership=F("plan__department"),
            plan_status=F("plan__status"),
            total=Count("id"),
            reviewed=Count("id", filter=Q(result_status__in=["Correct", "Error"])),
            correct=Count("id", filter=Q(result_status="Correct")),
            errors=Count("id", filter=Q(result_status="Error")),
            excluded=Count("id", filter=Q(result_status__in=["Pending", "Unable", "Not Counted"])),
            record_accuracy=Case(
                When(reviewed__gt=0, then=F("correct") * 100.0 / F("reviewed")), default=0, output_field=FloatField()
            ),
        )
    )
    context["rows"] = rows
    draft_rows = audit_plan_set.filter(status="Draft")
    context["draft_rows"] = draft_rows
    return render(request, "audit/audit_accuracy.html", context)
