from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import redirect, render

from core.context_processors import get_basic_info
from core.init_functions.db_init import *
from cycles.app_models.cycle_models import PICycle
from site_setting.models import Plant
from django.contrib.auth import logout

from variance.app_functions.report import get_live_var_context
from variance.app_functions.variance import exclude_excluded_parts
from variance.models import CycleVariance


def init_db(request):
    # init_admin_user()
    init_role()

    messages.success(request, "DB Init Finished")
    return redirect("core:home")


@login_required
def log_out(request):
    logout(request)
    return redirect("core:home")


def signup(request):
    if request.method == "POST":
        # Handle sign-up form submission
        username = request.POST.get("username")
        password = request.POST.get("password")
        # Add logic to create a new user
        # For example:
        # User.objects.create_user(username=username, password=password)
        messages.success(request, "Account created successfully. Please log in.")
        return redirect("core:login")
    return render(request, "core/signup.html")


@login_required
def home(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return render(request, "core/home.html", context)

    cycle = context["cycle_ref"]
    if not cycle:
        cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        context["cycle_ref"] = cycle
        if not cycle:
            return render(request, "core/home.html", context)

    curr_var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=cycle, plant=plant))
    if curr_var_set.exists():
        context["variance_summary"] = True
        context.update(get_live_var_context(curr_var_set))

    # Location Counts
    context["portal_sap_count"] = (
        cycle.sap_location_scope.filter(is_active=True).distinct().count()
        if cycle
        else plant.sap_locations.filter(is_active=True).distinct().count() if plant else 0
    )
    context["portal_physical_count"] = (
        cycle.physical_location_scope.filter(is_active=True).distinct().count()
        if cycle
        else plant.physical_locations.filter(is_active=True).distinct().count() if plant else 0
    )
    context["portal_sap_department_count"] = (
        cycle.sap_location_scope.filter(is_active=True).distinct("sap_location__department").count()
        if cycle
        else plant.sap_locations.filter(is_active=True).distinct("department").count() if plant else 0
    )
    if cycle:
        context["portal_part_count"] = cycle.parts.count()
        context["portal_book_line_count"] = cycle.book_lines.count()
        context["portal_book_qty_count"] = (
            cycle.book_lines.aggregate(total_qty=Sum("quantity"))["total_qty"] if cycle.book_lines.exists() else 0
        )
        context["portal_count_record_count"] = cycle.count_records.distinct().count()
        context["portal_count_rec_count"] = (
            cycle.count_records.aggregate(total_qty=Sum("quantity"))["total_qty"] if cycle.count_records.exists() else 0
        )

    else:
        context["portal_part_count"] = 0
        context["portal_book_line_count"] = 0
        context["portal_book_qty_count"] = 0
        context["portal_count_record_count"] = 0
        context["portal_count_rec_count"] = 0
    return render(request, "core/home.html", context)

    variance_metrics = None
    variance_group_rows = {}
    if cycle and user_has_action(request.user, "variance.view"):
        variance_locations, variance_allowed_ids = _variance_scope(request, plant, cycle)
        variance_lines = build_live_variance(cycle.pk, variance_allowed_ids)
        variance_metrics = variance_summary(variance_lines)
        variance_group_rows = {
            value: _variance_summary_group_rows(variance_lines, variance_locations, value) for value in VarianceSummaryGrouping.values
        }
    recent_captures = PICapture.objects.filter(cycle__plant=plant).select_related("cycle", "captured_by")[:5]
    return render(
        request,
        "portal/home.html",
        {
            "plant": plant,
            "cycle": cycle,
            "metrics": metrics,
            "variance_summary": variance_metrics,
            "variance_group_rows": variance_group_rows,
            "variance_group_choices": VarianceSummaryGrouping.choices,
            "variance_group_default": plant.variance_summary_default,
            "can_set_variance_default": can_set_variance_default,
            "recent_captures": recent_captures,
        },
    )


@login_required
def select_plant(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    plant = Plant.objects.filter(pk=request.POST.get("plant_id")).first()
    if not plant:
        messages.error(request, "Selected plant does not exist.")
        return redirect("core:home")

    request.session["selected_plant_id"] = plant.pk
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("core:home")


@login_required
def select_role(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    role = RoleAction.objects.filter(role=request.POST.get("role_id")).first()
    if not role:
        messages.error(request, "Selected Role does not exist.")
        return redirect("core:home")

    request.session["selected_role_id"] = role.role
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("core:home")
