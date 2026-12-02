from core._imports_for_views import *
from core.app_functions import get_paginated_obj
from core.context_processors import get_basic_info
from django.db.models import F
from cycles.app_models.cycle_models import CycleSAPLocation
from cycles.models import PICycle
from variance.app_functions.report import get_live_var_context, get_part_sap_matrix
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

    cycle_sap_locations = list(
        CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True)
        .values(code=F("sap_location__code"), department=F("sap_location__department"))
        .order_by("sap_location__department", "sap_location__code")
    )
    context["department_list"] = sorted(set({dept["department"] for dept in cycle_sap_locations}))
    context["sap_list"] = cycle_sap_locations
    context["bu_list"] = sorted(
        CycleVariance.objects.filter(cycle=active_cycle, plant=plant).values_list("part__business_unit", flat=True).distinct()
    )

    post_data = request.GET
    selected_department = post_data.get("department", "").strip()
    selected_sap = post_data.get("sap_location", "").strip().upper()
    selected_bu = post_data.get("business_unit", "").strip()
    selected_type = post_data.get("inventory_type", "").strip().upper()
    search = post_data.get("search", "").strip()
    show_var_only = post_data.get("show", "")
    has_search = False

    curr_var_set = CycleVariance.objects.filter(cycle=active_cycle, plant=plant)

    tk_set = CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True, sap_location__inventory_type="FII_OWNED")

    cs_set = CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True, sap_location__inventory_type="CONSIGNED")
    context.update(get_live_var_context(curr_var_set))
    if search:
        has_search = True
        curr_var_set = curr_var_set.filter(Q(part__part_number__icontains=search) | Q(part__description__icontains=search))
        context["search"] = search
    if selected_department:
        has_search = True
        curr_var_set = curr_var_set.filter(sap_department__icontains=selected_department)
        tk_set = tk_set.filter(sap_location__department__icontains=selected_department)
        cs_set = cs_set.filter(sap_location__department__icontains=selected_department)
        context["selected_department"] = selected_department
    if selected_sap:
        has_search = True
        curr_var_set = curr_var_set.filter(sap_code__icontains=selected_sap)
        tk_set = tk_set.filter(sap_location__code__icontains=selected_sap)
        cs_set = cs_set.filter(sap_location__code__icontains=selected_sap)
        context["selected_sap"] = selected_sap
    if selected_bu:
        has_search = True
        curr_var_set = curr_var_set.filter(part__business_unit__icontains=selected_bu)
        context["selected_bu"] = selected_bu
    if selected_type:
        has_search = True
        curr_var_set = curr_var_set.filter(sap_inventory_type__icontains=selected_type)
        context["selected_type"] = selected_type
    if show_var_only != "all":
        has_search = True
        curr_var_set = curr_var_set.exclude(variance_quantity=0)
        context["show_all"] = False
    else:
        context["show_all"] = True

    tk_locations = list(
        tk_set.values(code=F("sap_location__code"), department=F("sap_location__department")).order_by(
            "sap_location__department", "sap_location__code"
        )
    )
    context["tk_locations"] = tk_locations

    cs_locations = list(
        cs_set.values(code=F("sap_location__code"), department=F("sap_location__department")).order_by(
            "sap_location__department", "sap_location__code"
        )
    )
    context["cs_locations"] = cs_locations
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
    if has_search and not curr_var_set.exists():
        messages.error(request, "No matching part found.")
        return render(request, "variance/by_sap_location.html", context)

    # Paginate variance results
    part_sap_matrix_context = get_part_sap_matrix(curr_var_set, tk_locations, cs_locations)
    rows = part_sap_matrix_context.get("rows", [])

    # Apply pagination using existing function
    rows_ordered = sorted(rows, key=lambda x: x["tk_abs_var"], reverse=True)

    pagination_context = get_paginated_obj(rows_ordered, request.GET.get("page_num", 1), request.GET.get("per_page_element", 30))

    context["variance_row_count"] = len(rows_ordered)
    context.update(pagination_context)
    context.update(part_sap_matrix_context)

    return render(request, "variance/by_sap_location.html", context)
