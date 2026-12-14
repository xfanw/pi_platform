from django.db import IntegrityError, transaction

from core._imports_for_views import *
from core.app_functions import get_paginated_obj
from core.context_processors import get_basic_info
from core.excel_file_handler.inventory_ex_part import ex_part_batch_upload, ex_part_batch_validate, ex_part_excel_bytes
from cycles.models import ExcludedPart, PartMaster, TempExPartDetail, TempExPartMain
from site_setting.models import SAPLocation

PERMISSION = "Book Inventary.Exclude PN List"
REASON_MAX_LENGTH = 240


@login_required
def ex_part_setup(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view the exclude PN list. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "inventory/ex_parts.html", context)

    can_act, _ = check_permission(curr_user, plant, PERMISSION, True)
    context["may_change"] = can_act

    search = request.GET.get("search", "").strip()
    sap_location_filter = request.GET.get("sap_location", "").strip()

    ex_set = ExcludedPart.objects.filter(cycle=active_cycle).filter(Q(sap_location__plant=plant) | Q(sap_location__isnull=True))
    ex_set = ex_set.select_related("part", "sap_location")
    if search:
        ex_set = ex_set.filter(
            Q(part__part_number__icontains=search) | Q(part__description__icontains=search) | Q(reason__icontains=search)
        )
    if sap_location_filter == "ALL":
        ex_set = ex_set.filter(sap_location__isnull=True)
    elif sap_location_filter:
        ex_set = ex_set.filter(sap_location__code=sap_location_filter)

    context["search"] = search
    context["sap_location_filter"] = sap_location_filter
    context["sap_locations"] = SAPLocation.objects.filter(plant=plant).order_by("code")

    # Bottom Display
    ex_part_lines = ex_set.order_by("part__part_number", "sap_location__code")
    updated_context = get_paginated_obj(ex_part_lines, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))
    context["ex_part_line_row_count"] = ex_part_lines.count()
    context.update(updated_context)

    if (search or sap_location_filter) and not ex_set.exists():
        messages.error(request, "No excluded P/Ns match this search.")
    return render(request, "inventory/ex_parts.html", context)


@login_required
def ex_part_create(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to change the exclude PN list. {msg}"))
        return redirect("core:home")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")
    if request.method != "POST":
        messages.error(request, "Submit the form to add an exclusion.")
        return redirect("cycles:ex_part_setup")

    post_data = request.POST
    part_number = post_data.get("part_number", "").strip()
    reason = post_data.get("reason", "").strip()

    if not part_number or not reason:
        messages.error(request, "P/N and Reason are required.")
        return redirect("cycles:ex_part_setup")
    if len(reason) > REASON_MAX_LENGTH:
        messages.error(request, f"Reason cannot exceed {REASON_MAX_LENGTH} characters.")
        return redirect("cycles:ex_part_setup")

    part_ref = PartMaster.objects.filter(cycle=active_cycle_ref, part_number=part_number).first()
    if not part_ref:
        messages.error(request, f"P/N {part_number} is not in the current PN List.")
        return redirect("cycles:ex_part_setup")

    raw_ids = post_data.getlist("sap_location_ids")
    sap_location_refs = []
    if raw_ids:
        if any(
            not value.isascii() or not value.isdecimal() or len(value) > 19 or int(value) > 9223372036854775807 for value in raw_ids
        ):
            messages.error(request, "Invalid SAP Location selection.")
            return redirect("cycles:ex_part_setup")
        selected_ids = {int(value) for value in raw_ids}
        sap_location_refs = list(SAPLocation.objects.filter(plant=plant, pk__in=selected_ids).order_by("code"))
        if len(sap_location_refs) != len(selected_ids):
            messages.error(request, "One or more SAP Locations are not in this plant.")
            return redirect("cycles:ex_part_setup")
    elif "sap_location" in post_data:
        sap_location_code = post_data.get("sap_location", "").strip()
        if not sap_location_code:
            messages.error(request, "SAP Location is required.")
            return redirect("cycles:ex_part_setup")
        if sap_location_code.upper() != "ALL":
            sap_location_ref = SAPLocation.objects.filter(plant=plant, code=sap_location_code).first()
            if not sap_location_ref:
                messages.error(request, f"SAP Location {sap_location_code} is not in this plant.")
                return redirect("cycles:ex_part_setup")
            sap_location_refs = [sap_location_ref]

    existing = ExcludedPart.objects.filter(cycle=active_cycle_ref, part=part_ref)
    if sap_location_refs:
        duplicate = existing.filter(sap_location__in=sap_location_refs).exists()
        target_ids = [item.pk for item in sap_location_refs]
        scope_description = "the selected SAP Locations"
    else:
        duplicate = existing.filter(sap_location__isnull=True).exists()
        target_ids = [None]
        scope_description = "ALL SAP Locations"
    if duplicate:
        messages.error(request, f"P/N {part_number} is already excluded for one or more selected SAP Locations.")
        return redirect("cycles:ex_part_setup")

    try:
        ExcludedPart.objects.bulk_create(
            [
                ExcludedPart(
                    cycle=active_cycle_ref,
                    sap_location_id=sap_location_id,
                    part=part_ref,
                    reason=reason,
                    created_by=curr_user,
                    updated_by=curr_user,
                )
                for sap_location_id in target_ids
            ]
        )
    except IntegrityError:
        messages.error(request, "The exclusions could not be created due to a conflicting record. No changes were saved.")
        return redirect("cycles:ex_part_setup")
    messages.success(request, f"P/N {part_number} excluded for {scope_description}.")
    return redirect("cycles:ex_part_setup")


@login_required
def ex_part_delete(request, ex_part_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to change the exclude PN list. {msg}"))
        return redirect("core:home")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")

    existing_ex_part = ExcludedPart.objects.filter(id=ex_part_id)
    if not existing_ex_part.exists():
        messages.error(request, "Excluded part does NOT exist.")
        return redirect("cycles:ex_part_setup")

    existing_ex_part.delete()
    messages.success(request, "Excluded part deleted successfully.")
    return redirect("cycles:ex_part_setup")


@login_required
def ex_part_template_download(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    active_cycle_ref = context["cycle_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to download the template. {msg}"))
        return redirect("core:home")

    excel_file = ex_part_excel_bytes(plant)
    cycle_name = active_cycle_ref.name if active_cycle_ref else "no_active_cycle"
    return http_excel(excel_file, f"{plant.code}_Exclude_PN_{cycle_name}")


@login_required
def ex_part_file_upload(request):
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
        return redirect("cycles:ex_part_setup")

    try:
        status, result = ex_part_batch_upload(
            request.FILES.get("ex_part_file"), "Exclude PN", plant=plant, cycle=active_cycle_ref, actor=curr_user
        )
    except Exception as e:
        messages.error(request, f"File Validation Error, {clean_errors(e)}")
        return redirect("cycles:ex_part_setup")

    if status == "error":
        messages.error(request, result)
        return redirect("cycles:ex_part_setup")

    ex_part_batch_validate(result)
    messages.success(request, "Preview is ready. Review every row before confirming the import.")
    return redirect("cycles:ex_part_batch", batch_id=result.id)


@login_required
def ex_part_batch(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view this batch. {msg}"))
        return redirect("cycles:ex_part_setup")

    batch_ref = TempExPartMain.objects.filter(id=batch_id, cycle=context["cycle_ref"]).first()
    if not batch_ref:
        messages.error(request, "Batch does NOT exist.")
        return redirect("cycles:ex_part_setup")

    # Get all rows first to calculate counts
    all_rows = TempExPartDetail.objects.filter(batch=batch_ref).select_related("part", "sap_location").order_by("id")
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
    return render(request, "inventory/ex_part_batch.html", context)


@login_required
def ex_part_batch_confirm(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to import the exclude PN list. {msg}"))
        return redirect("cycles:ex_part_setup")

    if request.method != "POST":
        return redirect("cycles:ex_part_batch", batch_id=batch_id)

    batch_ref = TempExPartMain.objects.filter(id=batch_id, cycle=active_cycle_ref).first()
    if not batch_ref:
        messages.error(request, "Batch does NOT exist.")
        return redirect("cycles:ex_part_setup")

    try:
        with transaction.atomic():
            batch_ref = TempExPartMain.objects.select_for_update().get(pk=batch_ref.pk)
            if batch_ref.status != "Preview" or batch_ref.error_count:
                messages.error(request, "Only an error-free preview can be imported.")
                return redirect("cycles:ex_part_batch", batch_id=batch_ref.id)

            detail_set = TempExPartDetail.objects.filter(batch=batch_ref, is_valid=True).order_by("id")
            if detail_set.filter(sap_location__isnull=True).exists():
                messages.error(request, "ALL is not allowed in uploaded files. Specify a SAP Location and upload the file again.")
                return redirect("cycles:ex_part_batch", batch_id=batch_ref.id)

            details = list(detail_set.values_list("part_id", "sap_location_id", "reason"))
            existing = set(
                ExcludedPart.objects.filter(cycle=active_cycle_ref, part_id__in={part_id for part_id, _, _ in details}).values_list(
                    "part_id", "sap_location_id"
                )
            )
            new_exclusions = []
            skipped = 0
            for part_id, location_id, reason in details:
                key = (part_id, location_id)
                if key in existing:
                    skipped += 1
                    continue
                existing.add(key)
                new_exclusions.append(
                    ExcludedPart(
                        cycle=active_cycle_ref,
                        sap_location_id=location_id,
                        part_id=part_id,
                        reason=reason,
                        file_record=batch_ref.file_record,
                        created_by=curr_user,
                        updated_by=curr_user,
                    )
                )
            ExcludedPart.objects.bulk_create(new_exclusions)
            batch_ref.status = "Imported"
            batch_ref.imported_count = len(new_exclusions)
            batch_ref.skipped_row = skipped
            batch_ref.confirmed_at = datetime.now().astimezone()
            batch_ref.confirmed_by = curr_user
            batch_ref.updated_by = curr_user
            batch_ref.save()
    except Exception as e:
        messages.error(request, f"Error importing exclude PN list. {clean_errors(e)}")
        return redirect("cycles:ex_part_batch", batch_id=batch_ref.id)

    messages.success(request, f"{batch_ref.imported_count} excluded P/N lines imported; {batch_ref.skipped_row} duplicates skipped.")
    return redirect("cycles:ex_part_batch", batch_id=batch_ref.id)
