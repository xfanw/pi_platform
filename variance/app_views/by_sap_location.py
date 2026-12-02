from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from core._imports_for_views import *
from core.context_processors import get_basic_info
from django.db.models import F, FloatField
from django.db.models.functions import Abs, Cast, Greatest, Least, NullIf
from cycles.app_models.cycle_models import CycleSAPLocation
from cycles.models import PICycle
from variance.app_functions.report import get_live_var_context
from variance.models import CycleVariance

PERMISSION = "Variance.Variance by Location"


@login_required
def variance_by_sap_location(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view variance by location. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["is_closed"] = True
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return render(request, "variance/by_sap_location.html", context)

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_decide"] = can_manage

    sap_locations = CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True)

    # Filter from role assignment - only show count records user has access to
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        my_sap_list = my_sap_loc(curr_user, plant)
        sap_locations = sap_locations.filter(code__in=my_sap_list)

    context["department_list"] = sorted(set(sap_locations.values_list("sap_location__department", flat=True)))
    context["sap_list"] = sap_locations.values(code=F("sap_location__code"), department=F("sap_location__department")).order_by(
        "sap_location__department", "sap_location__code"
    )

    post_data = request.GET
    selected_department = post_data.get("department", "").strip()
    selected_sap = post_data.get("sap_location", "").strip().upper()
    search = post_data.get("search", "").strip()
    show_var_only = post_data.get("show", "all")
    has_search = False

    curr_var_set = CycleVariance.objects.filter(cycle=active_cycle, plant=plant)

    if search:
        has_search = True
        curr_var_set = curr_var_set.filter(Q(part__part_number__icontains=search) | Q(part__description__icontains=search))
        context["search"] = search
    if selected_department:
        has_search = True
        curr_var_set = curr_var_set.filter(sap_department__icontains=selected_department)
        context["selected_department"] = selected_department
    if selected_sap:
        has_search = True
        curr_var_set = curr_var_set.filter(sap_code__icontains=selected_sap)
        context["selected_sap"] = selected_sap

    if show_var_only != "all":
        curr_var_set = curr_var_set.exclude(variance_quantity=0)
        context["show_all"] = False
    else:
        context["show_all"] = True

    if has_search and not curr_var_set.exists():
        messages.error(request, "No matching part found.")
        return render(request, "variance/by_sap_location.html", context)

    if has_search:
        filtered_var_context = get_live_var_context(curr_var_set)
        context["has_search"] = True
        context["cs_abs_qty_filtered"] = filtered_var_context.get("cs_abs_qty")
        context["cs_avg_acc_filtered"] = filtered_var_context.get("cs_avg_acc")
        context["tk_abs_acc_filtered"] = filtered_var_context.get("tk_abs_acc")
        context["tk_abs_val_filtered"] = filtered_var_context.get("tk_abs_val")
        context["tk_net_acc_filtered"] = filtered_var_context.get("tk_net_acc")
        context["tk_net_val_filtered"] = filtered_var_context.get("tk_net_val")
        context["tk_count_value_filtered"] = filtered_var_context.get("tk_count_value")
        context["tk_book_value_filtered"] = filtered_var_context.get("tk_book_value")
        context["variance_rows"] = curr_var_set.annotate(
            cs_qty_accuracy=Case(
                When(sap_quantity=0, count_quantity=0, then=Value(100.0)),
                When(sap_quantity=0, then=Value(0.0)),
                default=(
                    Cast(Abs(Least("sap_quantity", "count_quantity")), FloatField())
                    / NullIf(Greatest("sap_quantity", "count_quantity"), Value(0))
                    * 100
                ),
                output_field=FloatField(),
            ),
            variance_quantity_abs=Abs("variance_quantity"),
            variance_value_abs=Abs("variance_value"),
        )

    return render(request, "variance/by_sap_location.html", context)
