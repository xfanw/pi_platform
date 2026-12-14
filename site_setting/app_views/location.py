import re

from django.db import IntegrityError, transaction
from django.db.models import Prefetch

from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from core._imports_for_views import *
from core.excel_file_handler.setting_location import (
    sub_location_batch_upload,
    sub_location_batch_validate,
    sub_location_excel_bytes,
)
from cycles.app_functions.cycle import *
from site_setting.models import (
    PhysicalLocation,
    SAPLocation,
    SubLocation,
    TempLocationDetail,
    TempLocationMain,
    TempSubLocationDetail,
    TempSubLocationMain,
)

# Create your views here.
PERMISSION = "Setting.Location"


def _editable_location(user, plant, location_id):
    if not location_id.isascii() or not location_id.isdecimal() or len(location_id) > 19 or int(location_id) > 9223372036854775807:
        return None
    locations = PhysicalLocation.objects.filter(pk=location_id, plant=plant).select_related("sap_location")
    if not is_global_manager(user) and not is_plant_manager(user, plant):
        locations = locations.filter(sap_location__code__in=my_sap_loc(user, plant))
    return locations.first()


@login_required
def location_setup(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view location setup. {msg}"))
        return redirect("core:home")

    sap_locations = SAPLocation.objects.filter(plant=plant, is_active=True)
    # Filter from role assignment - only show locations user has access to
    location_set = PhysicalLocation.objects.filter(plant=plant)
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        my_sap_list = my_sap_loc(curr_user, plant)
        location_set = location_set.filter(sap_location__code__in=my_sap_list)
        sap_locations = sap_locations.filter(code__in=my_sap_list)
    context["departments"] = sorted(set(sap_locations.values_list("department", flat=True)))
    context["sap_locations"] = list(sap_locations.values("id", "code", "department").order_by("department", "code"))

    # Search and Filter
    search_data = request.GET
    search = search_data.get("search", "").strip()
    department_filter = search_data.get("department", "").strip()
    sap_location_filter = search_data.get("sap_location", "").strip()
    status_filter = search_data.get("status", "").strip().upper()
    has_search = False
    if search:
        has_search = True
        location_set = location_set.filter(
            Q(name__icontains=search) | Q(sap_location__code__icontains=search) | Q(sap_location__department__icontains=search)
        )
    if department_filter:
        has_search = True
        location_set = location_set.filter(sap_location__department=department_filter)
    if sap_location_filter:
        has_search = True
        location_set = location_set.filter(sap_location__code=sap_location_filter)
    if status_filter == "ACTIVE":
        has_search = True
        location_set = location_set.filter(is_active=True)
    elif status_filter == "INACTIVE":
        has_search = True
        location_set = location_set.filter(is_active=False)

    context["search"] = search
    context["department_filter"] = department_filter
    context["sap_location_filter"] = sap_location_filter
    context["status_filter"] = status_filter

    # Bottom Display
    location_rows = (
        location_set.order_by("-id")
        .select_related("sap_location")
        .prefetch_related(Prefetch("sub_locations", queryset=SubLocation.objects.filter(plant=plant), to_attr="edit_sub_locations"))
    )
    updated_context = get_paginated_obj(location_rows, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))
    context["location_row_count"] = location_rows.count()
    context.update(updated_context)

    if has_search and not location_rows.exists():
        messages.error(request, "No Physical Locations found matching your search criteria.")

    return render(request, "site_setting/location_setup.html", context)


@login_required
def create_location(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create new physical location. {msg}"))
        return redirect("site_setting:location_setup")

    curr_time = datetime.now().astimezone()

    active_cycle_ref = context["cycle_ref"]
    post_data = request.POST
    sap_location_id = post_data.get("sap_location_id", "")
    physical_location = post_data.get("physical_location", "").strip()
    sub_locations = [name.strip() for name in re.split(r"[,\r\n]+", post_data.get("sub_locations", "")) if name.strip()]

    if sap_location_id == "" or physical_location == "":
        messages.error(request, "Some required fields are empty, fill all required fields. ")
        return redirect("site_setting:location_setup")

    if len(physical_location) > 160 or any(len(name) > 160 for name in sub_locations):
        messages.error(request, "Location and sub-location names must be at most 160 characters.")
        return redirect("site_setting:location_setup")
    if len(sub_locations) != len(set(sub_locations)):
        messages.error(request, "Sub-location names must be unique.")
        return redirect("site_setting:location_setup")
    if not sap_location_id.isdecimal() or len(sap_location_id) > 19 or int(sap_location_id) > 9223372036854775807:
        messages.error(request, "Selected SAP Location not found.")
        return redirect("site_setting:location_setup")

    sap_locations = SAPLocation.objects.filter(pk=sap_location_id, plant=plant, is_active=True)
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        sap_locations = sap_locations.filter(code__in=my_sap_loc(curr_user, plant))
    sap_location = sap_locations.first()
    if not sap_location:
        messages.error(request, "Selected SAP Location not found.")
        return redirect("site_setting:location_setup")

    location_ref = PhysicalLocation.objects.filter(sap_location_id=sap_location_id, name=physical_location).first()
    if location_ref:
        messages.error(request, f"Physical Location {physical_location} already exists under the selected SAP Location.")
        return redirect("site_setting:location_setup")

    try:
        with transaction.atomic():
            loc_ref = PhysicalLocation.objects.create(
                plant=plant,
                sap_location=sap_location,
                name=physical_location,
                created_at=curr_time,
                created_by=curr_user,
                updated_at=curr_time,
                updated_by=curr_user,
            )
            in_cycle = (
                active_cycle_ref and active_cycle_ref.sap_location_scope.filter(sap_location=sap_location, is_active=True).exists()
            )
            if in_cycle:
                add_physical_location_to_cycle(active_cycle_ref, loc_ref, curr_user)
            for name in sub_locations:
                sub_loc = SubLocation.objects.create(
                    plant=plant,
                    physical_location=loc_ref,
                    name=name,
                    created_by=curr_user,
                    updated_by=curr_user,
                )
                if in_cycle:
                    add_sub_location_to_cycle(active_cycle_ref, sub_loc, curr_user)
    except IntegrityError:
        messages.error(request, "A database constraint prevented creation of the location. No changes were saved.")
        return redirect("site_setting:location_setup")

    messages.success(request, f"Physical Location {physical_location} is created successfully. ")

    return redirect("site_setting:location_setup")


@login_required
def update_location(request, location_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to edit physical location. {msg}"))
        return redirect("site_setting:location_setup")
    if request.method != "POST":
        messages.error(request, "Submit the location form to save changes.")
        return redirect("site_setting:location_setup")

    active_cycle_ref = context["cycle_ref"]
    physical_location = _editable_location(curr_user, plant, location_id)
    if not physical_location:
        messages.error(request, "Physical Location not found.")
        return redirect("site_setting:location_setup")

    post_data = request.POST
    is_active = post_data.get("is_active", "").strip()
    if "physical_location" in post_data and post_data["physical_location"] != physical_location.name:
        messages.error(request, "The location name cannot be changed here.")
        return redirect("site_setting:location_setup")

    try:
        with transaction.atomic():
            old_active = physical_location.is_active
            physical_location.is_active = is_active == "active"
            physical_location.updated_by = curr_user
            physical_location.save(update_fields=["is_active", "updated_by", "updated_at"])
            if active_cycle_ref and old_active != physical_location.is_active:
                if (
                    physical_location.is_active
                    and active_cycle_ref.sap_location_scope.filter(
                        sap_location=physical_location.sap_location, is_active=True
                    ).exists()
                ):
                    add_physical_location_to_cycle(active_cycle_ref, physical_location, curr_user)
                    for sub_location in physical_location.sub_locations.filter(is_active=True, plant=plant):
                        add_sub_location_to_cycle(active_cycle_ref, sub_location, curr_user)
                elif (
                    not physical_location.is_active
                    and active_cycle_ref.physical_location_scope.filter(physical_location=physical_location).exists()
                ):
                    remove_physical_location_from_cycle(active_cycle_ref, physical_location, curr_user)
    except IntegrityError:
        messages.error(request, "A database constraint prevented the update. No changes were saved.")
        return redirect("site_setting:location_setup")

    messages.success(request, f"Physical Location {physical_location} is updated successfully. ")
    return redirect("site_setting:location_setup")


@login_required
def edit_location_sub_locations(request, location_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")
    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to edit sub-locations. {msg}"))
        return redirect("site_setting:location_setup")
    if request.method != "POST":
        messages.error(request, "Submit the sub-location form to save changes.")
        return redirect("site_setting:location_setup")

    location = _editable_location(curr_user, plant, location_id)
    if not location:
        messages.error(request, "Physical Location not found.")
        return redirect("site_setting:location_setup")

    raw_ids = request.POST.getlist("sub_location_id")
    if any(not value.isdecimal() or len(value) > 19 or int(value) > 9223372036854775807 for value in raw_ids):
        messages.error(request, "Invalid sub-location selection.")
        return redirect("site_setting:location_setup")
    ids = [int(value) for value in raw_ids]
    if len(ids) != len(set(ids)):
        messages.error(request, "Duplicate sub-location selection.")
        return redirect("site_setting:location_setup")
    new_names = [name.strip() for name in re.split(r"[,\r\n]+", request.POST.get("new_sub_locations", "")) if name.strip()]

    try:
        with transaction.atomic():
            location = PhysicalLocation.objects.select_for_update().get(pk=location.pk)
            existing = list(SubLocation.objects.select_for_update().filter(physical_location=location, plant=plant))
            if {item.pk for item in existing} != set(ids):
                messages.error(request, "Sub-locations changed. Reload the page and try again.")
                return redirect("site_setting:location_setup")

            if any(f"name_{item.pk}" in request.POST and request.POST[f"name_{item.pk}"] != item.name for item in existing):
                messages.error(request, "Existing sub-location names cannot be changed here.")
                return redirect("site_setting:location_setup")
            all_names = [item.name for item in existing] + new_names
            if any(len(name) > 160 for name in new_names):
                messages.error(request, "Sub-location names must be at most 160 characters.")
                return redirect("site_setting:location_setup")
            if len(all_names) != len(set(all_names)):
                messages.error(request, "Sub-location names must be unique.")
                return redirect("site_setting:location_setup")
            cycle = context["cycle_ref"]
            in_cycle = (
                cycle
                and location.is_active
                and cycle.physical_location_scope.filter(physical_location=location, is_active=True).exists()
            )
            for item in existing:
                was_active = item.is_active
                item.is_active = request.POST.get(f"active_{item.pk}") == "active"
                item.updated_by = curr_user
                item.save(update_fields=["is_active", "updated_by", "updated_at"])
                if cycle and was_active != item.is_active:
                    if item.is_active and in_cycle:
                        add_sub_location_to_cycle(cycle, item, curr_user)
                    elif not item.is_active and cycle.sub_location_scope.filter(sub_location=item).exists():
                        remove_sub_location_from_cycle(cycle, item, curr_user)
            for name in new_names:
                item = SubLocation.objects.create(
                    plant=plant, physical_location=location, name=name, created_by=curr_user, updated_by=curr_user
                )
                if in_cycle:
                    add_sub_location_to_cycle(cycle, item, curr_user)
    except IntegrityError:
        messages.error(request, "A database constraint prevented the update. No changes were saved.")
        return redirect("site_setting:location_setup")

    messages.success(request, "Sub-locations updated successfully.")
    return redirect("site_setting:location_setup")


@login_required
def location_template_download(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")
    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to download file. {msg}"))
        return redirect("site_setting:location_setup")

    excel_file = sub_location_excel_bytes(plant)

    return http_excel(excel_file, f"{plant.code}_sub_location")


def _upload_location_workbook(request, plant, curr_user, uploaded_file, return_url):
    allowed_sap_codes = None
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        allowed_sap_codes = my_sap_loc(curr_user, plant)
    status, result = sub_location_batch_upload(
        uploaded_file, "Sub Locations", plant=plant, actor=curr_user, allowed_sap_codes=allowed_sap_codes
    )
    if status == "error":
        messages.error(request, result)
        return redirect(return_url)
    batch = result
    sub_location_batch_validate(batch)
    batch.refresh_from_db()
    if batch.error_count:
        messages.error(request, "Preview created with validation errors. Correct the workbook and upload it again.")
    else:
        messages.success(request, "Preview is ready. Review every row before confirming the import.")
    return redirect("site_setting:sub_location_batch", batch_id=batch.id)


@login_required
def location_file_upload(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to upload file. {msg}"))
        return redirect("site_setting:location_setup")

    return _upload_location_workbook(request, plant, curr_user, request.FILES.get("location_file"), "site_setting:location_setup")


@login_required
def location_batch(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to add location. {msg}"))
        return redirect("site_setting:location_setup")

    batch_ref = TempLocationMain.objects.filter(id=batch_id).first()
    if not batch_ref:
        messages.error(request, "Batch doesn NOT exist. ")

    # Get all rows first to calculate counts
    all_rows = TempLocationDetail.objects.filter(batch=batch_ref).order_by("id")
    error_count = all_rows.filter(is_valid=False).count()

    # Get filter parameter from request, default to 'errors' only if there are errors, otherwise 'all'
    default_filter = "errors" if error_count > 0 else "all"
    filter_type = request.GET.get("filter", default_filter).lower()
    if filter_type not in ["all", "ready", "errors"]:
        filter_type = default_filter

    # Apply filter to rows
    if filter_type == "ready":
        rows = all_rows.filter(is_valid=True)
    elif filter_type == "errors":
        rows = all_rows.filter(is_valid=False)
    else:  # "all"
        rows = all_rows

    context["batch"] = batch_ref
    context["rows"] = rows
    context["filter_type"] = filter_type
    context["total_count"] = all_rows.count()
    context["ready_count"] = all_rows.filter(is_valid=True).count()
    context["error_count"] = error_count
    return render(request, "site_setting/location_batch.html", context)


@login_required
def location_batch_confirm(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create location. {msg}"))
        return redirect("site_setting:location_setup")

    curr_time = datetime.now().astimezone()
    batch_ref = TempLocationMain.objects.filter(id=batch_id).first()
    if not batch_ref:
        messages.error(request, "Batch doesn NOT exist. ")
    context["batch"] = batch_ref
    location_set = TempLocationDetail.objects.filter(batch=batch_ref).order_by("id")
    existing_plant_location = list(PhysicalLocation.objects.filter(plant=plant).values_list("name", "sap_location__code"))

    new_location = []
    try:
        for location_detail in location_set:
            update_row = True

            if (
                location_detail.name,
                location_detail.sap_location.code if location_detail.sap_location else None,
            ) in existing_plant_location:
                update_row = False
            if update_row:
                new_location.append(
                    PhysicalLocation(
                        plant=batch_ref.plant,
                        name=location_detail.name,
                        sap_location=location_detail.sap_location,
                        file_record=batch_ref.file_record,
                        created_by=curr_user,
                        updated_by=curr_user,
                    )
                )

        # TODO: Add Log

        active_cycle_ref = context["cycle_ref"]
        new_locs = PhysicalLocation.objects.bulk_create(new_location)
        if active_cycle_ref:
            for loc in new_locs:
                add_physical_location_to_cycle(active_cycle_ref, loc, curr_user)
    except Exception as e:
        messages.error(request, f"Error creating Physical Location. {clean_errors(e)}")
        return redirect("site_setting:location_batch", batch_id=batch_ref.id)

    batch_ref.status = "Imported"
    batch_ref.imported_count = len(new_location)
    batch_ref.skipped_row = location_set.count() - len(new_location)
    batch_ref.confirmed_at = curr_time
    batch_ref.confirmed_by = curr_user
    batch_ref.updated_by = curr_user
    batch_ref.updated_at = curr_time
    batch_ref.save()
    return redirect("site_setting:location_batch", batch_id=batch_ref.id)


@login_required
def sub_location_setup(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view sub location setup. {msg}"))
        return redirect("core:home")
    active_cycle_ref = context["cycle_ref"]
    physical_locations = PhysicalLocation.objects.filter(plant=plant, is_active=True)
    sap_locations = SAPLocation.objects.filter(plant=plant, is_active=True)

    # Filter from role assignment - only show sub-locations user has access to
    sub_location_set = SubLocation.objects.filter(plant=plant)
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        my_sap_list = my_sap_loc(curr_user, plant)
        sub_location_set = sub_location_set.filter(physical_location__sap_location__code__in=my_sap_list)
        physical_locations = physical_locations.filter(sap_location__code__in=my_sap_list)
        sap_locations = sap_locations.filter(code__in=my_sap_list)
    context["physical_locations"] = physical_locations
    context["sap_locations"] = sap_locations

    # Search and Filter
    search_data = request.GET
    search = search_data.get("search", "").strip()
    sap_location_filter = search_data.get("sap_location", "").strip()
    location_filter = search_data.get("location", "").strip()
    scope_filter = search_data.get("scope", "CURRENT").strip().upper()
    status_filter = search_data.get("status", "All").strip().upper()
    has_search = False
    if search:
        has_search = True
        sub_location_set = sub_location_set.filter(
            Q(name__icontains=search)
            | Q(physical_location__sap_location__code__icontains=search)
            | Q(physical_location__sap_location__department__icontains=search)
            | Q(physical_location__name__icontains=search)
        )
    if location_filter:
        has_search = True
        sub_location_set = sub_location_set.filter(physical_location__id=location_filter)
    if sap_location_filter:
        has_search = True
        sub_location_set = sub_location_set.filter(physical_location__sap_location__code=sap_location_filter)

    if scope_filter == "CURRENT":
        sub_location_set = sub_location_set.filter(cycle_scope__cycle=active_cycle_ref, cycle_scope__is_active=True).distinct()
    elif scope_filter == "OUTSIDE":
        has_search = True
        sub_location_set = sub_location_set.exclude(cycle_scope__cycle=active_cycle_ref, cycle_scope__is_active=True).distinct()
    elif scope_filter == "ALL":
        has_search = True

    if status_filter == "ACTIVE":
        has_search = True
        sub_location_set = sub_location_set.filter(is_active=True)
    elif status_filter == "INACTIVE":
        has_search = True
        sub_location_set = sub_location_set.filter(is_active=False)

    context["search"] = search
    context["location_filter"] = location_filter
    context["sap_location_filter"] = sap_location_filter
    context["status_filter"] = status_filter
    context["scope_filter"] = scope_filter

    # Bottom Display
    sub_location_rows = sub_location_set.order_by("-id").select_related("physical_location__sap_location")
    updated_context = get_paginated_obj(sub_location_rows, request.GET.get("page_num", 1), request.GET.get("per_page_element", 20))
    context.update(updated_context)
    context["sub_location_row_count"] = sub_location_rows.count()
    context["sub_location_in_current_pi"] = CycleSubLocation.objects.filter(
        sub_location__in=sub_location_rows, cycle=active_cycle_ref, is_active=True
    ).values_list("sub_location_id", flat=True)

    if has_search and not sub_location_rows.exists():
        messages.error(request, "No Physical Sub-locations found matching your search criteria.")

    return render(request, "site_setting/location_sub_setup.html", context)


@login_required
def create_sub_location(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create new sub-location.{msg}"))
        return redirect("site_setting:sub_location_setup")

    curr_time = datetime.now().astimezone()
    active_cycle_ref = context["cycle_ref"]

    post_data = request.POST
    physical_location_id = post_data.get("physical_location_id", "")
    name = post_data.get("name", "").strip()

    if physical_location_id == "" or name == "":
        messages.error(request, "Some required fields are empty, fill all required fields. ")
        return redirect("site_setting:sub_location_setup")

    pysical_location = PhysicalLocation.objects.filter(pk=physical_location_id).first()
    if not pysical_location:
        messages.error(request, "Selected Parent Location not found.")
        return redirect("site_setting:sub_location_setup")

    sub_location_ref = SubLocation.objects.filter(physical_location_id=physical_location_id, name=name).first()
    if sub_location_ref:
        messages.error(request, f"Sub-Location {name} already exists under the selected Parent Location.")
        return redirect("site_setting:sub_location_setup")

    sub_loc = SubLocation.objects.create(
        plant=pysical_location.plant,
        physical_location_id=physical_location_id,
        name=name,
        created_at=curr_time,
        created_by=curr_user,
        updated_at=curr_time,
        updated_by=curr_user,
    )

    messages.success(request, f"Sub-Location {name} is created successfully. ")
    if active_cycle_ref:
        add_sub_location_to_cycle(active_cycle_ref, sub_loc, curr_user)
    return redirect("site_setting:sub_location_setup")


@login_required
def update_sub_location(request, sub_location_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to edit sub-location.{msg}"))
        return redirect("site_setting:location_setup")

    active_cycle_ref = context["cycle_ref"]
    curr_time = datetime.now().astimezone()

    sub_location = SubLocation.objects.filter(pk=sub_location_id).first()
    if not sub_location:
        messages.error(request, "Sub-Location not found.")
        return redirect("site_setting:sub_location_setup")

    post_data = request.POST
    is_active = post_data.get("is_active", "").strip()

    SubLocation.objects.filter(pk=sub_location_id).update(
        is_active=is_active == "active",
        updated_at=curr_time,
        updated_by=curr_user,
    )

    messages.success(request, f"Sub-Location {sub_location.name} is updated successfully. ")
    if active_cycle_ref:
        sub_location.refresh_from_db()
        if is_active == "active":
            add_sub_location_to_cycle(active_cycle_ref, sub_location, curr_user)
        else:
            remove_sub_location_from_cycle(active_cycle_ref, sub_location, curr_user)
    return redirect("site_setting:sub_location_setup")


@login_required
def sub_location_template_download(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")
    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to download file. {msg}"))
        return redirect("site_setting:sub_location_setup")

    excel_file = sub_location_excel_bytes(plant)

    return http_excel(excel_file, f"{plant.code}_Loc&Sub-Loc")


@login_required
def sub_location_file_upload(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to upload file. {msg}"))
        return redirect("site_setting:sub_location_setup")

    return _upload_location_workbook(request, plant, curr_user, request.FILES.get("sub_loc_file"), "site_setting:sub_location_setup")


@login_required
def sub_location_batch(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to add sub location. {msg}"))
        return redirect("site_setting:sub_location_setup")

    batch_ref = TempSubLocationMain.objects.filter(id=batch_id, plant=plant).first()
    if not batch_ref:
        messages.error(request, "Batch does not exist in this plant.")
        return redirect("site_setting:location_setup")
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        allowed = my_sap_loc(curr_user, plant)
        batch_rows = TempSubLocationDetail.objects.filter(batch=batch_ref)
        if batch_rows.filter(
            Q(sap_location__isnull=False) & ~Q(sap_location__code__in=allowed)
            | Q(sap_location__isnull=True, physical_location__isnull=False) & ~Q(physical_location__sap_location__code__in=allowed)
        ).exists():
            messages.error(request, "This batch includes SAP locations outside your scope.")
            return redirect("site_setting:location_setup")

    # Get all rows first to calculate counts
    all_rows = (
        TempSubLocationDetail.objects.filter(batch=batch_ref)
        .select_related("sap_location", "physical_location__sap_location")
        .order_by("id")
    )
    error_count = all_rows.filter(is_valid=False).count()

    # Get filter parameter from request, default to 'errors' only if there are errors, otherwise 'all'
    default_filter = "errors" if error_count > 0 else "all"
    filter_type = request.GET.get("filter", default_filter).lower()
    if filter_type not in ["all", "ready", "errors"]:
        filter_type = default_filter

    # Apply filter to rows
    if filter_type == "ready":
        rows = all_rows.filter(is_valid=True)
    elif filter_type == "errors":
        rows = all_rows.filter(is_valid=False)
    else:  # "all"
        rows = all_rows

    context["batch"] = batch_ref
    context["rows"] = rows
    context["filter_type"] = filter_type
    context["total_count"] = all_rows.count()
    context["ready_count"] = all_rows.filter(is_valid=True).count()
    context["error_count"] = error_count
    return render(request, "site_setting/location_sub_batch.html", context)


@login_required
def sub_location_batch_confirm(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create sub location. {msg}"))
        return redirect("site_setting:sub_location_setup")
    if request.method != "POST":
        messages.error(request, "Submit the confirmation form to import this batch.")
        return redirect("site_setting:location_setup")
    try:
        with transaction.atomic():
            batch_ref = TempSubLocationMain.objects.select_for_update().filter(id=batch_id, plant=plant).first()
            if not batch_ref:
                messages.error(request, "Batch does not exist in this plant.")
                return redirect("site_setting:location_setup")
            if batch_ref.status != "Preview" or batch_ref.error_count:
                messages.error(request, "Only a valid, unconfirmed preview can be imported.")
                return redirect("site_setting:sub_location_batch", batch_id=batch_id)
            rows = list(
                TempSubLocationDetail.objects.filter(batch=batch_ref)
                .select_related("sap_location", "physical_location__sap_location")
                .order_by("id")
            )
            if not rows or any(not row.is_valid for row in rows):
                messages.error(request, "The batch contains invalid rows and cannot be imported.")
                return redirect("site_setting:sub_location_batch", batch_id=batch_id)

            sap_ids = {
                row.sap_location_id or (row.physical_location.sap_location_id if row.physical_location_id else None) for row in rows
            }
            sap_locations = {item.pk: item for item in SAPLocation.objects.filter(pk__in=sap_ids, plant=plant, is_active=True)}
            if None in sap_ids or len(sap_locations) != len(sap_ids):
                messages.error(request, "A SAP location is no longer active or available in this plant.")
                return redirect("site_setting:sub_location_batch", batch_id=batch_id)
            if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
                allowed = my_sap_loc(curr_user, plant)
                if any(sap.code not in allowed for sap in sap_locations.values()):
                    messages.error(request, "This batch includes SAP locations outside your scope.")
                    return redirect("site_setting:location_setup")

            cycle = context["cycle_ref"]
            cycle_sap_ids = set()
            cycle_location_ids = set()
            if cycle:
                cycle_sap_ids = set(cycle.sap_location_scope.filter(is_active=True).values_list("sap_location_id", flat=True))
                cycle_location_ids = set(
                    cycle.physical_location_scope.filter(is_active=True).values_list("physical_location_id", flat=True)
                )
            locations = {}
            imported_rows = 0
            for row in rows:
                sap_id = row.sap_location_id or row.physical_location.sap_location_id
                location_name = row.physical_location_name or (row.physical_location.name if row.physical_location_id else "")
                if not location_name or len(location_name) > 160 or len(row.name) > 160:
                    messages.error(request, "The batch contains invalid location names and cannot be imported.")
                    transaction.set_rollback(True)
                    return redirect("site_setting:sub_location_batch", batch_id=batch_id)
                key = (sap_id, location_name)
                created_location = False
                if key not in locations:
                    location, created_location = PhysicalLocation.objects.get_or_create(
                        plant=plant,
                        sap_location=sap_locations[sap_id],
                        name=location_name,
                        defaults={"created_by": curr_user, "updated_by": curr_user, "file_record": batch_ref.file_record},
                    )
                    locations[key] = location
                    if created_location and cycle and sap_id in cycle_sap_ids:
                        add_physical_location_to_cycle(cycle, location, curr_user)
                        cycle_location_ids.add(location.pk)
                location = locations[key]
                created_sub_location = False
                if row.name:
                    sub_location, created_sub_location = SubLocation.objects.get_or_create(
                        plant=plant,
                        physical_location=location,
                        name=row.name,
                        defaults={"created_by": curr_user, "updated_by": curr_user, "file_record": batch_ref.file_record},
                    )
                    if created_sub_location and cycle and location.is_active and location.pk in cycle_location_ids:
                        add_sub_location_to_cycle(cycle, sub_location, curr_user)
                if created_location or created_sub_location:
                    imported_rows += 1

            batch_ref.status = "Imported"
            batch_ref.imported_count = imported_rows
            batch_ref.skipped_row = len(rows) - imported_rows
            batch_ref.confirmed_at = datetime.now().astimezone()
            batch_ref.confirmed_by = curr_user
            batch_ref.updated_by = curr_user
            batch_ref.save(
                update_fields=["status", "imported_count", "skipped_row", "confirmed_at", "confirmed_by", "updated_by", "updated_at"]
            )
    except IntegrityError:
        messages.error(request, "A database constraint prevented the import. No changes were saved.")
        return redirect("site_setting:sub_location_batch", batch_id=batch_id)
    return redirect("site_setting:sub_location_batch", batch_id=batch_id)
