from core._imports_for_views import *
from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from core.context_processors import get_basic_info
from count.models import CountRecord
from cycles.app_models.cycle_models import CycleSAPLocation
from site_setting.system_setting.sys_settings import SysSet

PERMISSION = "Count.Count Results"


@login_required
def count_result(request):
    # TODO: Add Audit Correction logic
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view Count Results. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "count/results.html", context)

    sap_locations = list(
        CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True).values_list("sap_location__code", flat=True)
    )
    count_records = CountRecord.objects.filter(cycle=active_cycle)

    # Filter from role assignment - only show count records user has access to
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        my_sap_list = my_sap_loc(curr_user, plant)
        count_records = count_records.filter(sap_location__code__in=my_sap_list)
        sap_locations = [loc for loc in sap_locations if loc in my_sap_list]

    # Search and Filter
    search_data = request.GET
    search = search_data.get("search", "").strip()
    source_filter = search_data.get("source", "").strip()
    sap_location_filter = search_data.get("sap_location", "").strip()
    has_search = False
    if search:
        has_search = True
        count_records = count_records.filter(
            Q(part__part_number__icontains=search)
            | Q(part__description__icontains=search)
            | Q(tag_number__icontains=search)
            | Q(sap_location__code__icontains=search)
            | Q(sap_location__department__icontains=search)
            | Q(counter_name__icontains=search)
            | Q(physical_location__name__icontains=search)
            | Q(sub_location__name__icontains=search)
        )

    if sap_location_filter:
        has_search = True
        count_records = count_records.filter(Q(sap_location__code__icontains=sap_location_filter))

    if source_filter:
        has_search = True
        count_records = count_records.filter(Q(source__icontains=source_filter))

    context["search"] = search
    context["source_filter"] = source_filter
    context["source_choices"] = SysSet().get_val("COUNT_SOURCE")
    context["sap_filter"] = sap_location_filter
    context["sap_locations"] = sap_locations

    # Bottom Display with Pagination
    count_records_ordered = count_records.order_by("-id").select_related(
        "part", "sap_location", "physical_location", "sub_location", "entered_by"
    )
    updated_context = get_paginated_obj(count_records_ordered, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))
    context["count_record_row_count"] = count_records_ordered.count()
    context.update(updated_context)

    if has_search and not count_records_ordered.exists():
        messages.warning(request, "No Count Exceptions / Pending Items found matching your search criteria.")
    return render(request, "count/results.html", context)
