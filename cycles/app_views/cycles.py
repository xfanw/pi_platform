from core._imports_for_views import *
from django.db import transaction

from count.models import CountLoadBatch
from cycles.app_functions.cycle import gen_cycle_name
from cycles.models import (
    CyclePhysicalLocation,
    CycleSAPLocation,
    CycleSubLocation,
    PICycle,
    TempCycleTagMain,
    TempExPartMain,
    TempPartMain,
    TempSAPPartMain,
)
from site_setting.models import PhysicalLocation, SAPLocation, SubLocation
from variance.app_models.capture_models import PICapture

PERMISSION = "Setting.PI Cycles"


def active_cycle_locations(plant, sap_locations):
    locations = PhysicalLocation.objects.filter(plant=plant, sap_location__in=sap_locations, is_active=True)
    sub_locations = SubLocation.objects.filter(plant=plant, physical_location__in=locations, is_active=True)
    return locations, sub_locations


# Create your views here.
@login_required
def cycles(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view PI Cycles. {msg}"))
        return redirect("core:home")

    can_manage_cycle, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["may_manage_cycles"] = can_manage_cycle

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["cycle_holder"] = gen_cycle_name(plant.code)

        sap_locations = SAPLocation.objects.filter(plant=plant, is_active=True).order_by("code")
        context["sap_locations"] = sap_locations

        locations = PhysicalLocation.objects.filter(sap_location__in=sap_locations, is_active=True).order_by(
            "sap_location__code", "name"
        )
        context["locations"] = locations

        sub_locations = SubLocation.objects.filter(physical_location__in=locations, is_active=True).order_by(
            "physical_location__sap_location__code", "physical_location__name", "name"
        )
        context["sub_locations"] = sub_locations
    else:
        context["open_cycle"] = active_cycle
    context["cycle_history"] = PICycle.objects.filter(plant=plant).order_by("-id")
    final_capture = PICapture.objects.filter(cycle=active_cycle, capture_type="FIVE_DAY_FINAL", processing_status="COMPLETE").first()
    # context["close_final_capture"] = True if final_capture else False
    context["close_final_capture"] = True

    can_view_captures, _ = check_permission(curr_user, plant, "5-Day Update.Capture History")
    context["can_view_captures"] = can_view_captures

    context.update(
        {
            # "close_blockers": ["a", "b"],
        }
    )

    return render(request, "cycles/cycles.html", context)


@login_required
def review_cycle(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return json_error("No Plant is available in your approved scope.")

    can_act, _ = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        return json_error("You do NOT have permission to create PI Cycles.")

    raw_ids = request.GET.getlist("sap_location_ids")
    pi_name = request.GET.get("pi_name", "").strip()
    if not pi_name:
        return json_error("PI name is required.")
    if PICycle.objects.filter(name=pi_name, plant=plant).exists():
        return json_error(f"A PI with this name already exists: {pi_name}")
    if not raw_ids:
        return json_error("Select at least one SAP location.")
    try:
        sap_location_ids = {int(value) for value in raw_ids}
    except ValueError:
        return json_error("Invalid SAP location selection.")
    if len(sap_location_ids) != len(raw_ids):
        return json_error("Invalid SAP location selection.")
    sap_locations = SAPLocation.objects.filter(pk__in=sap_location_ids, plant=plant, is_active=True)
    if sap_locations.count() != len(sap_location_ids):
        return json_error("One or more SAP locations are outside this plant or inactive.")

    locations, sub_locations = active_cycle_locations(plant, sap_locations)
    return json_success(
        sap_location_count=len(sap_location_ids),
        physical_location_count=locations.count(),
        sub_location_count=sub_locations.count(),
    )


@login_required
def create_cycle(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view PI Cycles. {msg}"))
        return redirect("core:home")

    curr_time = datetime.now().astimezone()
    post_data = request.POST

    sap_location_ids = post_data.getlist("sap_location_ids", [])
    if not sap_location_ids:
        messages.error(request, "At least one SAP Location is required.")
        return redirect("cycles:cycles")

    cycle_name = post_data.get("cycle_name", "").strip()
    if PICycle.objects.filter(plant=plant, status="OPEN").exists():
        messages.error(request, "This plant already has an open PI Cycle.")
        return redirect("cycles:cycles")

    sap_location_set = SAPLocation.objects.filter(pk__in=sap_location_ids, plant=plant, is_active=True)
    if sap_location_set.count() != len(sap_location_ids):
        messages.error(request, "One or more SAP Locations are outside this plant or inactive.")
        return redirect("cycles:cycles")

    location_set, sub_location_set = active_cycle_locations(plant, sap_location_set)
    if not location_set.exists():
        messages.error(request, "At least one active Physical Location is required in the selected SAP locations.")
        return redirect("cycles:cycles")

    try:
        cycle_ref = PICycle.objects.create(
            plant=plant,
            name=cycle_name,
            status="OPEN",
            opened_at=curr_time,
            opened_by=curr_user,
            created_at=curr_time,
            created_by=curr_user,
            updated_at=curr_time,
            updated_by=curr_user,
        )

        CycleSAPLocation.objects.bulk_create(
            [
                CycleSAPLocation(
                    plant=plant,
                    cycle=cycle_ref,
                    sap_location=item,
                    created_by=curr_user,
                    updated_by=curr_user,
                )
                for item in sap_location_set
            ]
        )
        CyclePhysicalLocation.objects.bulk_create(
            [
                CyclePhysicalLocation(
                    plant=plant,
                    cycle=cycle_ref,
                    physical_location=item,
                    created_by=curr_user,
                    updated_by=curr_user,
                )
                for item in location_set
            ]
        )
        CycleSubLocation.objects.bulk_create(
            [
                CycleSubLocation(
                    plant=plant,
                    cycle=cycle_ref,
                    sub_location=item,
                    created_by=curr_user,
                    updated_by=curr_user,
                )
                for item in sub_location_set
            ]
        )
    except Exception as e:
        messages.error(request, mark_safe(f"Error Creating New Cycle {cycle_name}. {clean_errors(e)}"))
        return redirect("cycles:cycles")

    messages.success(request, f"Cycle {cycle_name} created and opened.")
    return redirect("cycles:cycles")


@login_required
def close_cycle(request, cycle_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view PI Cycles. {msg}"))
        return redirect("core:home")

    with transaction.atomic():
        cycle = PICycle.objects.select_for_update().filter(pk=cycle_id, plant=plant, status="OPEN").first()
        if not cycle:
            messages.error(request, "Open PI Cycle not found for this plant.")
            return redirect("cycles:cycles")
        # if not PICapture.objects.filter(cycle=cycle, capture_type="FIVE_DAY_FINAL", processing_status="COMPLETE").exists():
        #     messages.error(request, "A completed 5-Day Final capture is required before closing the cycle.")
        #     return redirect("cycles:cycles")

        for batch_model in (CountLoadBatch, TempCycleTagMain, TempPartMain, TempSAPPartMain, TempExPartMain):
            batch_model.objects.filter(cycle=cycle, status__in=["Error", "Preview"]).delete()

        curr_time = datetime.now().astimezone()
        PICycle.objects.filter(pk=cycle.pk).update(
            status="CLOSED",
            closed_at=curr_time,
            closed_by=curr_user,
            updated_at=curr_time,
            updated_by=curr_user,
        )

    messages.success(request, f"Cycle closed successfully.")
    return redirect("cycles:cycles")
