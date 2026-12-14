from django.db import DatabaseError, transaction
from django.db.models import Count
from django.utils import timezone
from django.views.decorators.http import require_POST

from core._imports_for_views import *
from core.app_functions import get_paginated_obj
from core.context_processors import get_basic_info
from core.excel_file_handler.cycle_tag_range import tag_batch_upload, tag_batch_validate, tag_range_excel_bytes
from count.models import CycleTagDetail
from cycles.app_functions.cycle_tag import create_tag_range_detail, create_tag_range_details
from cycles.models import (
    CyclePhysicalLocation,
    CycleSAPLocation,
    CycleTagRange,
    TempCycleTagDetail,
    TempCycleTagMain,
)
from site_setting.models import PhysicalLocation

PERMISSION = "Setting.Tag Range"


@login_required
def tag_setup(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view tag range setup. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "cycles/cycle_tags.html", context)

    cycle_sap_locations = list(
        CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True).values_list(
            "sap_location__code", "sap_location__department"
        )
    )

    cycle_physical_locations = list(
        CyclePhysicalLocation.objects.filter(cycle=active_cycle, is_active=True).values(
            loc_name=F("physical_location__name"), sap_code=F("physical_location__sap_location__code")
        )
    )

    context["cycle_sap_locations"] = cycle_sap_locations
    context["cycle_physical_locations"] = cycle_physical_locations
    # Search and Filter
    search_data = request.GET
    search = search_data.get("search", "").strip()
    tag_range_set = CycleTagRange.objects.filter(plant=plant)
    has_search = False
    if search:
        has_search = True
        tag_range_set = tag_range_set.filter(
            Q(sap_location__code__icontains=search)
            | Q(sap_location__department__icontains=search)
            | Q(physical_location__name__icontains=search)
        )

    context["search"] = search
    if has_search and not tag_range_set.exists():
        messages.error(request, "No Tag Ranges found matching your search criteria.")
        return render(request, "cycles/cycle_tags.html", context)
    # Bottom Display
    tag_range_rows = tag_range_set.order_by("-id").select_related("sap_location", "physical_location")
    updated_context = get_paginated_obj(tag_range_rows, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))
    context["tag_range_row_count"] = tag_range_rows.count()
    context.update(updated_context)

    return render(request, "cycles/cycle_tags.html", context)


@login_required
def tag_create(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create tag range. {msg}"))
        return redirect("core:home")

    curr_time = datetime.now().astimezone()
    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")

    post_data = request.POST

    sap_location = post_data.get("sap_location", "")
    location = post_data.get("location", "").strip()
    start_number = post_data.get("start_number", "").strip()
    end_number = post_data.get("end_number", "").strip()
    if not start_number or not end_number:
        messages.error(request, "Start Number and End Number are required.")
        return redirect("cycles:tag_setup")

    if not start_number.isnumeric() or not end_number.isnumeric():
        messages.error(request, "Start Number and End Number must be numeric.")
        return redirect("cycles:tag_setup")

    if int(start_number) > int(end_number):
        messages.error(request, "Start Number cannot be greater than End Number.")
        return redirect("cycles:tag_setup")

    physical_location = PhysicalLocation.objects.filter(
        plant=plant,
        sap_location__code=sap_location,
        name=location,
    ).first()

    if not physical_location:
        messages.error(request, "Invalid Physical Location selected.")
        return redirect("cycles:tag_setup")
    existing_range = CycleTagRange.objects.filter(end_number__gte=start_number, start_number__lte=end_number).order_by("-created_at")
    if existing_range.exists():
        msg = "<table class='table-center'><tr><th>Plant</th><th>Cycle</th><th>SAP Location</th><th>Physical Location</th><th>Start Number</th><th>End Number</th></tr>"
        for existing_item in existing_range[:5]:
            msg += f"<tr><td>{existing_item.plant.code}</td><td>{existing_item.cycle.name}</td><td>{existing_item.sap_location.code}</td><td>{existing_item.physical_location.name}</td><td>{existing_item.start_number}</td><td>{existing_item.end_number}</td></tr>"
        msg += "</table>"
        messages.error(request, mark_safe(f"Overlapping tag range exists.<br><br>{msg}"))
        return redirect("cycles:tag_setup")

    tag_range = CycleTagRange.objects.create(
        plant=plant,
        cycle=active_cycle_ref,
        sap_location=physical_location.sap_location,
        physical_location=physical_location,
        start_number=start_number,
        end_number=end_number,
        tag_count=int(end_number) - int(start_number) + 1,
        created_at=curr_time,
        created_by=curr_user,
        updated_by=curr_user,
    )
    create_tag_range_detail(tag_range)
    messages.success(request, f"Tag range {start_number} {end_number} created successfully.")
    return redirect("cycles:tag_setup")


@login_required
def tag_range_remove(request, range_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create tag ranges. {msg}"))
        return redirect("cycles:tag_setup")

    existing_range = CycleTagRange.objects.filter(id=range_id)
    if not existing_range.exists():
        messages.error(request, "Tag range does NOT exist.")
        return redirect("cycles:tag_setup")
    used_tag = CycleTagDetail.objects.filter(tag_range__id=range_id, is_counted=True)
    if used_tag.exists():
        messages.error(request, "Tag range cannot be removed as it has counted tags.")
        return redirect("cycles:tag_setup")
    existing_range.delete()
    messages.success(request, "Tag range has been successfully removed.")
    return redirect("cycles:tag_setup")


@login_required
def tag_template_download(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    active_cycle_ref = context["cycle_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create tag range. {msg}"))
        return redirect("core:home")

    excel_file = tag_range_excel_bytes(plant, active_cycle_ref)
    cycle_name = active_cycle_ref.name if active_cycle_ref else "no_active_cycle"
    return http_excel(excel_file, f"{plant.code}_Tag_Range_{cycle_name}")


@login_required
def tag_file_upload(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    active_cycle_ref = context["cycle_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to upload file. {msg}"))
        return redirect("cycles:tag_setup")

    try:
        status, msg = tag_batch_upload(
            request.FILES.get("upload_tag_range"), "Tag Ranges", plant=plant, cycle=active_cycle_ref, actor=request.user
        )
        if status == "error":
            messages.error(request, msg)
            return redirect("cycles:tag_setup")
        # TODO: Keep Log

        batch = msg
        tag_batch_validate(batch)
        batch.refresh_from_db()

        if batch.error_count:
            messages.error(
                request,
                "Preview created with validation errors. Correct the workbook and upload it again.",
            )
        else:
            messages.success(
                request,
                "Preview is ready. Review every row before confirming the import.",
            )
        return redirect("cycles:tag_batch", batch_id=batch.id)
    except Exception as e:
        messages.error(request, f"File Validation Error, {clean_errors(e)}")
        return redirect("cycles:tag_setup")


@login_required
def tag_batch(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view counter roster. {msg}"))
        return redirect("cycles:tag_setup")

    batch_ref = TempCycleTagMain.objects.filter(id=batch_id, plant=plant).first()
    if not batch_ref:
        messages.error(request, "Batch does not exist in your approved plant.")
        return redirect("cycles:tag_setup")

    all_rows = TempCycleTagDetail.objects.filter(batch=batch_ref)
    counts = all_rows.aggregate(
        total_count=Count("id"),
        ready_count=Count("id", filter=Q(is_valid=True)),
        error_count=Count("id", filter=Q(is_valid=False)),
    )
    default_filter = "errors" if counts["error_count"] else "all"
    filter_type = request.GET.get("filter", default_filter).strip().lower()
    if filter_type not in ("all", "ready", "errors"):
        filter_type = default_filter

    rows = all_rows
    if filter_type == "ready":
        rows = rows.filter(is_valid=True)
    elif filter_type == "errors":
        rows = rows.filter(is_valid=False)

    context["batch"] = batch_ref
    context["rows"] = rows.select_related("sap_location", "physical_location").order_by("id")
    context["filter_type"] = filter_type
    context.update(counts)
    return render(request, "cycles/cycle_tag_batch.html", context)


@login_required
@require_POST
def tag_batch_confirm(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        messages.error(request, "No active cycle is available.")
        return redirect("cycles:tag_setup")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create tag ranges. {msg}"))
        return redirect("cycles:tag_setup")

    try:
        with transaction.atomic():
            batch_ref = TempCycleTagMain.objects.select_for_update().filter(id=batch_id, plant=plant, cycle=active_cycle).first()
            if not batch_ref:
                messages.error(request, "Batch does not exist in the active cycle.")
                return redirect("cycles:tag_setup")
            if batch_ref.status != "Preview" or batch_ref.error_count:
                messages.error(request, "Only a valid preview batch can be confirmed.")
                return redirect("cycles:tag_batch", batch_id=batch_id)

            tag_rows = (
                TempCycleTagDetail.objects.filter(batch=batch_ref)
                .order_by("id")
                .values("plant_id", "cycle_id", "sap_location_id", "physical_location_id", "start_number", "end_number", "is_valid")
            )
            new_tag_ranges = []
            for row in tag_rows.iterator(chunk_size=1000):
                if (
                    not row["is_valid"]
                    or row["plant_id"] != plant.pk
                    or row["cycle_id"] != active_cycle.pk
                    or row["sap_location_id"] is None
                    or row["physical_location_id"] is None
                    or row["start_number"] > row["end_number"]
                ):
                    raise ValueError("The batch contains invalid tag ranges.")
                new_tag_ranges.append(
                    CycleTagRange(
                        plant_id=row["plant_id"],
                        cycle_id=row["cycle_id"],
                        start_number=row["start_number"],
                        end_number=row["end_number"],
                        tag_count=row["end_number"] - row["start_number"] + 1,
                        sap_location_id=row["sap_location_id"],
                        physical_location_id=row["physical_location_id"],
                        file_record=batch_ref.file_record,
                        created_by=curr_user,
                        updated_by=curr_user,
                    )
                )
            if not new_tag_ranges:
                raise ValueError("The batch contains no tag ranges.")

            created_ranges = CycleTagRange.objects.bulk_create(new_tag_ranges, batch_size=500)
            if any(tag_range.pk is None for tag_range in created_ranges):
                raise DatabaseError("Tag range IDs were not returned after import.")
            create_tag_range_details(created_ranges)

            curr_time = timezone.now()
            batch_ref.status = "Imported"
            batch_ref.imported_count = len(created_ranges)
            batch_ref.skipped_row = 0
            batch_ref.confirmed_at = curr_time
            batch_ref.confirmed_by = curr_user
            batch_ref.updated_by = curr_user
            batch_ref.updated_at = curr_time
            batch_ref.save(
                update_fields=["status", "imported_count", "skipped_row", "confirmed_at", "confirmed_by", "updated_by", "updated_at"]
            )
    except (DatabaseError, ValueError) as e:
        messages.error(request, f"Error creating Cycle Tag Ranges. {clean_errors(e)}")
        return redirect("cycles:tag_batch", batch_id=batch_id)
    return redirect("cycles:tag_batch", batch_id=batch_id)
