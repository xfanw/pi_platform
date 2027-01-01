from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import redirect, render

from access_control.app_functions import check_permission, is_global_manager, is_plant_manager, my_sap_loc
from core.app_functions import http_excel
from core.context_processors import get_basic_info
from core.home_dashboard import audit_summary, cycle_stages, variance_summary_excel_bytes, variance_summary_rows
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
    context = get_basic_info(request)
    form = PasswordChangeForm(request.user, request.POST or None)
    for field in form.fields.values():
        field.widget.attrs["autocomplete"] = "new-password"
    context["form"] = form
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        Profile.objects.update_or_create(user=user, defaults={"password_changed": False})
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
    export_excel = request.GET.get("export") == "excel"
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        if export_excel:
            return HttpResponseBadRequest("No plant is available in your approved scope.")
        return render(request, "core/home.html", context)

    cycle = context["cycle_ref"]
    if not cycle:
        cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        context["cycle_ref"] = cycle
        if not cycle:
            if export_excel:
                return HttpResponseBadRequest("No PI cycle is available.")
            return render(request, "core/home.html", context)

    allowed_codes = None
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        allowed_codes = list(my_sap_loc(curr_user, plant))

    can_live, _ = check_permission(curr_user, plant, "Variance.Live Variance Report")
    can_location, _ = check_permission(curr_user, plant, "Variance.Variance by Location")
    can_audit, _ = check_permission(curr_user, plant, "Audit.Audit Accuracy")
    context["home_can_live"] = can_live
    context["home_can_location"] = can_location
    context["home_can_audit"] = can_audit
    view = request.GET.get("view", "sap")
    context["home_view"] = view if view in ("sap", "own", "bu") else "sap"

    if export_excel and not (can_live or can_location):
        return HttpResponseForbidden("You do not have permission to export the variance summary.")

    if can_live or can_location:
        curr_var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=cycle, plant=plant))
        if allowed_codes is not None:
            curr_var_set = curr_var_set.filter(sap_code__in=allowed_codes)
        if export_excel:
            rows = variance_summary_rows(curr_var_set, context["home_view"], can_live, can_location)
            return http_excel(
                variance_summary_excel_bytes(rows, context["home_view"]),
                f"{cycle.name}_Variance_Summary_{context['home_view']}",
            )
        if curr_var_set.exists():
            context["variance_summary"] = True
            context["home_has_tk"] = curr_var_set.filter(is_cs=False).exists()
            context["home_has_cs"] = curr_var_set.filter(is_cs=True).exists()
            context.update(get_live_var_context(curr_var_set))
            context["home_summary_rows"] = variance_summary_rows(curr_var_set, context["home_view"], can_live, can_location)

    context["home_stages"] = cycle_stages(cycle, allowed_codes)
    if can_audit:
        context["home_audit"] = audit_summary(cycle, allowed_codes)

    can_view_captures, _ = check_permission(curr_user, plant, "5-Day Update.Capture History")
    context["home_can_view_captures"] = can_view_captures
    if can_view_captures:
        context["important_captures"] = (
            PICapture.objects.filter(cycle=cycle, capture_type__in=["BASELINE", "FIVE_DAY_FINAL"])
            .select_related("captured_by")
            .order_by("captured_at", "-pk")
        )
        context["home_captures"] = (
            PICapture.objects.filter(cycle=cycle, capture_type="CHECKPOINT")
            .select_related("captured_by")
            .order_by("-captured_at", "-pk")[:4]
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
