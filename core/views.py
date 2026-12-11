from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import redirect, render

from access_control.app_functions import check_permission
from core.context_processors import get_basic_info
from core.init_functions.db_init import *
from cycles.app_models.cycle_models import PICycle
from site_setting.models import Plant
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from access_control.forms import UserCreateForm
from core.models import Profile
from variance.app_functions.report import get_live_var_context
from variance.app_functions.variance import exclude_excluded_parts
from variance.app_models.capture_models import PICapture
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


@login_required
def password_change(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return redirect("core:home")
    form = PasswordChangeForm(request.user, request.POST or None)
    for field in form.fields.values():
        field.widget.attrs["autocomplete"] = "new-password"
    context["form"] = form
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        Profile.objects.update_or_create(user=user, defaults={"password_changed": True})
        messages.success(request, "Password changed successfully.")
        return redirect("core:home")
    return render(request, "core/password_change.html", context)


def signup(request):
    if request.user.is_authenticated:
        return redirect("core:home")

    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                Profile.objects.update_or_create(user=user, defaults={"pending_approval": True})
        except Exception as e:
            messages.error(request, f"Could not create account: {e}")
        else:
            messages.success(
                request,
                "Account created successfully. An administrator must assign you a role before you can use the platform. Please log in.",
            )
            return redirect("core:login")
    return render(request, "core/signup.html", {"form": form})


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

    can_view_captures, _ = check_permission(curr_user, plant, "5-Day Update.Capture History")
    context["home_can_view_captures"] = can_view_captures
    if can_view_captures:
        context["recent_inportant_captures"] = (
            PICapture.objects.filter(cycle=cycle, capture_type__in=("BASELINE", "FIVE_DAY_FINAL"))
            .select_related("cycle")
            .order_by("captured_at", "pk")
        )
        context["recent_checkpoints"] = (
            PICapture.objects.filter(cycle=cycle, capture_type="CHECKPOINT").select_related("cycle").order_by("captured_at", "pk")
        )
    return render(request, "core/home.html", context)


@login_required
def select_plant(request):
    from django.utils.http import url_has_allowed_host_and_scheme
    from core.models import Profile

    plant = Plant.objects.filter(pk=request.POST.get("plant_id")).first()
    if not plant:
        messages.error(request, "Selected plant does not exist.")
        return redirect("core:home")

    Profile.objects.update_or_create(user=request.user, defaults={"last_plant": plant.code})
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
