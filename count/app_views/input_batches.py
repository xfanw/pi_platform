from django.db import DatabaseError, transaction
from django.core.exceptions import ValidationError
from django.db.models import Exists, Max, OuterRef
from django.utils import timezone
from django.views.decorators.http import require_POST

from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from audit.models import AuditCorrection, AuditRecord
from core._imports_for_views import *
from core.constants import COUNT_BATCH_HEADERS
from core.context_processors import get_basic_info
from core.excel_file_handler.count_batch import count_batch_upload, count_batch_validate, count_excel_bytes
from count.models import CountIntakeException, CountRecord, CycleTagDetail, TempCountLoadDetail, CountLoadBatch
from cycles.app_models.cycle_models import CycleSAPLocation, CycleSubLocation
from cycles.app_models.cycle_models import CyclePhysicalLocation
from cycles.app_models.inventory_models import PartMaster
from variance.app_functions.variance import (
    delete_variance_count,
    delete_variance_counts,
    update_variance_count,
    update_variance_counts,
)

PERMISSION = "Count.Count Result Upload"


def _count_sap_scope(user, plant):
    if is_global_manager(user) or is_plant_manager(user, plant):
        return None
    return my_sap_loc(user, plant)


@login_required
def count_upload(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view manual key-in. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return render(request, "count/batches.html", context)

    sap_scope = _count_sap_scope(curr_user, plant)
    context["my_sap_loc"] = sorted(sap_scope) if sap_scope is not None else None

    context["batches"] = CountLoadBatch.objects.filter(cycle=active_cycle, upload_with_tag=False).order_by("-created_at")
    return render(request, "count/batches.html", context)


@login_required
def count_template_download(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create count template. {msg}"))
        return redirect("core:home")

    active_cycle_ref = context["cycle_ref"]
    excel_file = count_excel_bytes(plant)
    cycle_name = active_cycle_ref.name if active_cycle_ref else "no_active_cycle"
    return http_excel(excel_file, f"{plant.code}_Count_upload_Template_{cycle_name}")


@login_required
def count_file_upload(request):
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
        messages.error(request, mark_safe(f"You do NOT have permission to upload file. {msg}"))
        return redirect("count:count_upload")

    try:
        status, msg = count_batch_upload(
            request.FILES.get("file"),
            "Count Upload",
            plant=plant,
            note=request.POST.get("note", ""),
            cycle=active_cycle_ref,
            actor=request.user,
            allowed_sap_locations=_count_sap_scope(curr_user, plant),
        )
        if status == "error":
            messages.error(request, msg)
            return redirect("count:count_upload")
        # TODO: Keep Log

        batch = msg
        count_batch_validate(batch)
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
        return redirect("count:count_batch", batch_id=batch.id)
    except Exception as e:
        messages.error(request, f"File Validation Error, {clean_errors(e)}")
        return redirect("count:count_upload")


@login_required
def count_batch(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view counter roster. {msg}"))
        return redirect("count:count_upload")

    sap_scope = _count_sap_scope(curr_user, plant)
    context["my_sap_loc"] = sorted(sap_scope) if sap_scope is not None else None
    batch_ref = CountLoadBatch.objects.filter(id=batch_id, cycle__plant=plant).first()
    if not batch_ref:
        messages.error(request, "Batch does not exist.")
        return redirect("count:count_upload")

    # Get all rows first to calculate counts
    all_rows = TempCountLoadDetail.objects.filter(batch=batch_ref).order_by("id")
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

    search = request.GET.get("search", "").strip()
    if search:
        rows = rows.filter(
            Q(raw_part_number__icontains=search)
            | Q(part__part_number__icontains=search)
            | Q(part__description__icontains=search)
            | Q(sap_location__code__icontains=search)
            | Q(physical_location__name__icontains=search)
            | Q(sub_location__name__icontains=search)
            | Q(tag_number__icontains=search)
            | Q(counter_name__icontains=search)
        )
    # Bottom Display
    location_rows = rows.select_related("part", "sap_location", "physical_location", "sub_location").order_by("id")
    updated_context = get_paginated_obj(location_rows, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))
    context["location_row_count"] = location_rows.count()
    context.update(updated_context)
    if batch_ref.status == "Imported" and context["cycle_ref"] and batch_ref.cycle_id == context["cycle_ref"].id:
        page = context["current_page_obj"]
        page.object_list = list(page.object_list)
        row_ids = [str(row.id) for row in page.object_list if row.part_id]
        records = (
            CountRecord.objects.filter(batch=batch_ref, cycle=batch_ref.cycle, source=batch_ref.source, source_record_key__in=row_ids)
            .select_related("part", "sap_location", "physical_location", "sub_location")
            .annotate(
                has_audits=Exists(AuditRecord.objects.filter(source_count_record_id=OuterRef("pk")))
                | Exists(AuditCorrection.objects.filter(count_record_id=OuterRef("pk")))
            )
        )
        records_by_row = {record.source_record_key: record for record in records if not record.has_audits}
        sap_codes = sap_scope
        for row in page.object_list:
            record = records_by_row.get(str(row.id))
            if record and (sap_codes is None or record.sap_location.code in sap_codes):
                row.imported_record = record
    context["batch"] = batch_ref
    context["filter_type"] = filter_type
    context["search"] = search
    context["count_batch_headers"] = COUNT_BATCH_HEADERS
    context["total_count"] = all_rows.count()
    context["ready_count"] = all_rows.filter(is_valid=True).count()
    context["error_count"] = error_count
    return render(request, "count/batch_detail.html", context)


@login_required
@require_POST
def count_batch_add_record(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to add count records. {msg}"))
        return redirect("count:count_upload")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref or not context["active_cycle_can_modify_counts"]:
        messages.error(request, "Count records cannot be modified for the active cycle.")
        return redirect("count:count_upload")

    part_number = request.POST.get("part_number", "").strip().upper()
    sap_code = request.POST.get("sap_location", "").strip().upper()
    location_name = request.POST.get("location", "").strip()
    sub_location_name = request.POST.get("sub_location", "").strip()
    quantity_value = request.POST.get("quantity", "").strip()
    counter_name = request.POST.get("counter_name", "").strip()
    receive_date = request.POST.get("receive_date", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()

    if not part_number or not sap_code or not location_name or not quantity_value:
        messages.error(request, "PN, SAP Location, Location and Qty are required.")
        return redirect("count:count_batch", batch_id=batch_id)

    try:
        quantity = CountRecord._meta.get_field("quantity").clean(quantity_value, None)
    except ValidationError:
        messages.error(request, "Qty must be a valid number of 0 or more.")
        return redirect("count:count_batch", batch_id=batch_id)
    if not quantity.is_finite() or quantity < 0:
        messages.error(request, "Qty must be a valid number of 0 or more.")
        return redirect("count:count_batch", batch_id=batch_id)

    field_limits = {
        "PN": (part_number, 80),
        "Location": (location_name, 160),
        "Sub Location": (sub_location_name, 160),
        "Counter": (counter_name, 160),
        "Receive Date": (receive_date, 80),
        "S/N": (serial_number, 80),
    }
    for field_name, (value, limit) in field_limits.items():
        if len(value) > limit:
            messages.error(request, f"{field_name} cannot exceed {limit} characters.")
            return redirect("count:count_batch", batch_id=batch_id)

    sap_scope = _count_sap_scope(curr_user, plant)
    if sap_scope is not None and sap_code not in sap_scope:
        messages.error(request, f"SAP Location {sap_code} is outside your approved scope.")
        return redirect("count:count_batch", batch_id=batch_id)

    try:
        with transaction.atomic():
            batch_ref = (
                CountLoadBatch.objects.select_for_update().filter(id=batch_id, cycle__plant=plant, upload_with_tag=False).first()
            )
            if not batch_ref:
                messages.error(request, "Batch does not exist.")
                return redirect("count:count_upload")
            if batch_ref.cycle_id != active_cycle_ref.id or batch_ref.status != "Imported":
                messages.error(request, "Records can only be added to an imported batch in the active cycle.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            if batch_ref.created_by_id != curr_user.id:
                messages.error(request, "Only the uploader can add records to this batch.")
                return redirect("count:count_batch", batch_id=batch_ref.id)

            cycle_sap_location = (
                CycleSAPLocation.objects.filter(
                    plant=plant,
                    cycle=batch_ref.cycle,
                    sap_location__code=sap_code,
                    is_active=True,
                )
                .select_related("sap_location")
                .first()
            )
            if not cycle_sap_location:
                messages.error(request, f"SAP Location {sap_code} does not exist in this cycle.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            sap_location = cycle_sap_location.sap_location

            part = PartMaster.objects.filter(cycle=batch_ref.cycle, part_number=part_number).first()
            if not part:
                messages.error(request, f"Part Number {part_number} does not exist in this cycle.")
                return redirect("count:count_batch", batch_id=batch_ref.id)

            cycle_physical_location = (
                CyclePhysicalLocation.objects.filter(
                    plant=plant,
                    cycle=batch_ref.cycle,
                    physical_location__sap_location=sap_location,
                    physical_location__name=location_name,
                    is_active=True,
                )
                .select_related("physical_location")
                .first()
            )
            if not cycle_physical_location:
                messages.error(request, f"Location {location_name} does not exist in {sap_code}.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            physical_location = cycle_physical_location.physical_location

            sub_location = None
            if sub_location_name:
                cycle_sub_location = (
                    CycleSubLocation.objects.filter(
                        plant=plant,
                        cycle=batch_ref.cycle,
                        sub_location__physical_location=physical_location,
                        sub_location__name=sub_location_name,
                        is_active=True,
                    )
                    .select_related("sub_location")
                    .first()
                )
                if not cycle_sub_location:
                    messages.error(
                        request,
                        f"Sub Location {sub_location_name} does not exist in {sap_code} > {location_name}.",
                    )
                    return redirect("count:count_batch", batch_id=batch_ref.id)
                sub_location = cycle_sub_location.sub_location

            now = timezone.now()
            counter_name = counter_name.title() if counter_name else curr_user.first_name
            row_number = (TempCountLoadDetail.objects.filter(batch=batch_ref).aggregate(max_row=Max("row_number"))["max_row"] or 0) + 1
            upload_detail = TempCountLoadDetail.objects.create(
                row_number=row_number,
                batch=batch_ref,
                part=part,
                raw_part_number="",
                cycle=batch_ref.cycle,
                sap_location=sap_location,
                physical_location=physical_location,
                sub_location=sub_location,
                quantity=quantity,
                counter_name=counter_name,
                receive_date=receive_date,
                serial_number=serial_number,
                validation_errors=[],
                is_valid=True,
                created_by=curr_user,
                updated_by=curr_user,
            )
            count_record = CountRecord.objects.create(
                part=part,
                cycle=batch_ref.cycle,
                batch=batch_ref,
                source=batch_ref.source,
                source_record_key=str(upload_detail.id),
                sap_location=sap_location,
                physical_location=physical_location,
                sub_location=sub_location,
                quantity=quantity,
                counter_name=counter_name,
                receive_date=receive_date,
                serial_number=serial_number,
                initial_quantity=quantity,
                entered_by=curr_user,
                entered_at=now,
                accepted_at=now,
                accepted_by=curr_user,
                editable=False,
            )
            update_variance_count(count_record)

            batch_ref.imported_count += 1
            batch_ref.updated_by = curr_user
            batch_ref.save(update_fields=["imported_count", "updated_by", "updated_at"])
    except (DatabaseError, ValidationError, ValueError) as e:
        messages.error(request, f"Could not add count record. {clean_errors(e)}")
        return redirect("count:count_batch", batch_id=batch_id)

    messages.success(request, "Count record added successfully.")
    return redirect("count:count_batch", batch_id=batch_id)


@login_required
@require_POST
def count_batch_edit_imported(request, item_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to edit count records. {msg}"))
        return redirect("count:count_upload")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref or not context["active_cycle_can_modify_counts"]:
        messages.error(request, "Count records cannot be modified for the active cycle.")
        return redirect("count:count_upload")

    batch_id = (
        TempCountLoadDetail.objects.filter(
            pk=item_id,
            batch__cycle__plant=plant,
            batch__upload_with_tag=False,
        )
        .values_list("batch_id", flat=True)
        .first()
    )
    if not batch_id:
        messages.error(request, "The uploaded record was not found.")
        return redirect("count:count_upload")

    sap_code = request.POST.get("sap_location", "").strip().upper()
    location_name = request.POST.get("location", "").strip()
    sub_location_name = request.POST.get("sub_location", "").strip()
    quantity_value = request.POST.get("quantity", "").strip()
    counter_name = request.POST.get("counter_name", "").strip()
    receive_date = request.POST.get("receive_date", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()
    if not sap_code or not location_name or not quantity_value:
        messages.error(request, "SAP Location, Location and Qty are required.")
        return redirect("count:count_batch", batch_id=batch_id)

    try:
        quantity = CountRecord._meta.get_field("quantity").clean(quantity_value, None)
    except ValidationError:
        messages.error(request, "Qty must be a valid number of 0 or more.")
        return redirect("count:count_batch", batch_id=batch_id)
    if not quantity.is_finite() or quantity < 0:
        messages.error(request, "Qty must be a valid number of 0 or more.")
        return redirect("count:count_batch", batch_id=batch_id)

    field_limits = {
        "Location": (location_name, 160),
        "Sub Location": (sub_location_name, 160),
        "Counter": (counter_name, 160),
        "Receive Date": (receive_date, 80),
        "S/N": (serial_number, 80),
    }
    for field_name, (value, limit) in field_limits.items():
        if len(value) > limit:
            messages.error(request, f"{field_name} cannot exceed {limit} characters.")
            return redirect("count:count_batch", batch_id=batch_id)

    sap_scope = _count_sap_scope(curr_user, plant)
    if sap_scope is not None and sap_code not in sap_scope:
        messages.error(request, f"SAP Location {sap_code} is outside your approved scope.")
        return redirect("count:count_batch", batch_id=batch_id)

    try:
        with transaction.atomic():
            upload_record = (
                TempCountLoadDetail.objects.select_for_update(of=("self",))
                .filter(pk=item_id, batch__cycle__plant=plant, batch__upload_with_tag=False)
                .first()
            )
            if not upload_record:
                messages.error(request, "The uploaded record was not found.")
                return redirect("count:count_upload")

            batch_ref = CountLoadBatch.objects.select_for_update().filter(pk=upload_record.batch_id).first()
            if not batch_ref or batch_ref.cycle_id != active_cycle_ref.id or batch_ref.status != "Imported":
                messages.error(request, "Only records in an imported batch in the active cycle can be edited.")
                return redirect("count:count_batch", batch_id=upload_record.batch_id)
            if batch_ref.created_by_id != curr_user.id:
                messages.error(request, "Only the uploader can edit records in this batch.")
                return redirect("count:count_batch", batch_id=upload_record.batch_id)

            count_record = (
                CountRecord.objects.select_for_update()
                .filter(
                    batch=batch_ref,
                    cycle=active_cycle_ref,
                    source=batch_ref.source,
                    source_record_key=str(upload_record.id),
                )
                .first()
            )
            if not count_record or not upload_record.part_id or count_record.part_id != upload_record.part_id:
                messages.error(request, "The corresponding count record was not found.")
                return redirect("count:count_batch", batch_id=batch_ref.id)

            if sap_scope is not None and count_record.sap_location.code not in sap_scope:
                messages.error(request, "This count record is outside your approved scope.")
                return redirect("count:count_batch", batch_id=batch_ref.id)

            cycle_sap_location = (
                CycleSAPLocation.objects.filter(
                    plant=plant,
                    cycle=batch_ref.cycle,
                    sap_location__code=sap_code,
                    is_active=True,
                )
                .select_related("sap_location")
                .first()
            )
            if not cycle_sap_location:
                messages.error(request, f"SAP Location {sap_code} does not exist in this cycle.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            sap_location = cycle_sap_location.sap_location

            cycle_physical_location = (
                CyclePhysicalLocation.objects.filter(
                    plant=plant,
                    cycle=batch_ref.cycle,
                    physical_location__sap_location=sap_location,
                    physical_location__name=location_name,
                    is_active=True,
                )
                .select_related("physical_location")
                .first()
            )
            if not cycle_physical_location:
                messages.error(request, f"Location {location_name} does not exist in {sap_code}.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            physical_location = cycle_physical_location.physical_location

            sub_location = None
            if sub_location_name:
                cycle_sub_location = (
                    CycleSubLocation.objects.filter(
                        plant=plant,
                        cycle=batch_ref.cycle,
                        sub_location__physical_location=physical_location,
                        sub_location__name=sub_location_name,
                        is_active=True,
                    )
                    .select_related("sub_location")
                    .first()
                )
                if not cycle_sub_location:
                    messages.error(
                        request,
                        f"Sub Location {sub_location_name} does not exist in {sap_code} > {location_name}.",
                    )
                    return redirect("count:count_batch", batch_id=batch_ref.id)
                sub_location = cycle_sub_location.sub_location

            old_sap_location_id = count_record.sap_location_id
            if old_sap_location_id != sap_location.id:
                delete_variance_count(count_record)

            now = timezone.now()
            counter_name = counter_name.title()
            count_record.sap_location = sap_location
            count_record.physical_location = physical_location
            count_record.sub_location = sub_location
            count_record.quantity = quantity
            count_record.counter_name = counter_name
            count_record.receive_date = receive_date
            count_record.serial_number = serial_number
            count_record.entered_by = curr_user
            count_record.entered_at = now
            count_record.save()

            upload_record.sap_location = sap_location
            upload_record.physical_location = physical_location
            upload_record.sub_location = sub_location
            upload_record.quantity = quantity
            upload_record.counter_name = counter_name
            upload_record.receive_date = receive_date
            upload_record.serial_number = serial_number
            upload_record.updated_by = curr_user
            upload_record.save()

            update_variance_count(count_record)
    except (DatabaseError, ValidationError, ValueError) as e:
        messages.error(request, f"Could not update count record. {clean_errors(e)}")
        return redirect("count:count_batch", batch_id=batch_id)

    messages.success(request, "Count record updated successfully.")
    return redirect("count:count_batch", batch_id=batch_ref.id)


@login_required
def count_batch_confirm(request, batch_id):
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
        messages.error(request, mark_safe(f"You do NOT have permission to create part lists. {msg}"))
        return redirect("count:count_upload")
    new_records = []
    new_ex_records = []
    try:
        with transaction.atomic():
            batch_ref = (
                CountLoadBatch.objects.select_for_update().filter(id=batch_id, cycle=active_cycle_ref, cycle__plant=plant).first()
            )
            if not batch_ref:
                messages.error(request, "Batch does not exist in the active cycle.")
                return redirect("count:count_upload")
            if batch_ref.status != "Preview" or batch_ref.error_count:
                messages.error(request, "Only a valid preview batch can be confirmed.")
                return redirect("count:count_batch", batch_id=batch_ref.id)

            count_set = (
                TempCountLoadDetail.objects.filter(batch=batch_ref, is_valid=True)
                .select_related("part", "sap_location")
                .order_by("id")
            )
            sap_scope = _count_sap_scope(curr_user, plant)
            if sap_scope is not None and count_set.exclude(sap_location__code__in=sap_scope).exists():
                messages.error(request, "The batch contains SAP Locations outside your approved scope. No records were imported.")
                return redirect("count:count_batch", batch_id=batch_ref.id)
            curr_time = timezone.now()
            for count_detail in count_set.iterator(chunk_size=1000):
                if count_detail.cycle_id != active_cycle_ref.id:
                    raise ValueError("A batch row belongs to a different cycle.")
                if count_detail.part_id:
                    new_records.append(
                        CountRecord(
                            part=count_detail.part,
                            cycle=active_cycle_ref,
                            batch=batch_ref,
                            file_record=batch_ref.file_record,
                            source=batch_ref.source,
                            source_record_key=str(count_detail.id),
                            sap_location=count_detail.sap_location,
                            physical_location_id=count_detail.physical_location_id,
                            sub_location_id=count_detail.sub_location_id,
                            tag_number=count_detail.tag_number,
                            receive_date=count_detail.receive_date,
                            serial_number=count_detail.serial_number,
                            quantity=count_detail.quantity,
                            counter_name=count_detail.counter_name,
                            initial_quantity=count_detail.quantity,
                            entered_by=curr_user,
                            entered_at=curr_time,
                            accepted_at=curr_time,
                            accepted_by=curr_user,
                            editable=False,
                        )
                    )
                else:
                    new_ex_records.append(
                        CountIntakeException(
                            batch=batch_ref,
                            file_record=batch_ref.file_record,
                            cycle=active_cycle_ref,
                            raw_part_number=count_detail.raw_part_number,
                            source=batch_ref.source,
                            status="Pending",
                            tag_number=count_detail.tag_number,
                            receive_date=count_detail.receive_date,
                            serial_number=count_detail.serial_number,
                            quantity=count_detail.quantity,
                            counter_name=count_detail.counter_name,
                            sap_location=count_detail.sap_location,
                            physical_location_id=count_detail.physical_location_id,
                            sub_location_id=count_detail.sub_location_id,
                            created_at=curr_time,
                            created_by=curr_user,
                            updated_by=curr_user,
                        )
                    )
            new_count_record_set = CountRecord.objects.bulk_create(new_records)
            new_count_ex_record_set = CountIntakeException.objects.bulk_create(new_ex_records)

            update_variance_counts(new_count_record_set, active_cycle_ref, plant)

            tag_assignments = {}
            for record in new_count_record_set:
                if record.tag_number:
                    if record.pk is None:
                        raise DatabaseError("Count record IDs were not returned after import.")
                    tag_assignments[int(record.tag_number)] = (record.pk, None)
            for record in new_count_ex_record_set:
                if record.tag_number:
                    if record.pk is None:
                        raise DatabaseError("Count exception IDs were not returned after import.")
                    tag_assignments[int(record.tag_number)] = (None, record.pk)

            if tag_assignments:
                tags = CycleTagDetail.objects.select_for_update().in_bulk(tag_assignments, field_name="tag_number")
                for tag_number, tag in tags.items():
                    tag.count_record_id, tag.exception_record_id = tag_assignments[tag_number]
                    tag.is_counted = True
                    tag.updated_by = curr_user
                CycleTagDetail.objects.bulk_update(
                    tags.values(), ["count_record", "exception_record", "is_counted", "updated_by"], batch_size=500
                )

            batch_ref.status = "Imported"
            batch_ref.imported_count = len(new_records) + len(new_ex_records)
            batch_ref.updated_by = curr_user
            batch_ref.updated_at = curr_time
            batch_ref.save(update_fields=["status", "imported_count", "updated_by", "updated_at"])
    except (DatabaseError, ValueError) as e:
        messages.error(request, f"Error importing count records. {clean_errors(e)}")
        return redirect("count:count_batch", batch_id=batch_id)

    return redirect("count:count_batch", batch_id=batch_ref.id)


@login_required
def count_batch_revoke(request, batch_id):
    curr_user = request.user
    curr_time = datetime.now().astimezone()
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("core:home")
    if not context["active_cycle_can_modify_counts"]:
        messages.error(request, "Count records cannot be modified for the active cycle.")
        return redirect("count:count_upload")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create part lists. {msg}"))
        return redirect("count:count_upload")

    with transaction.atomic():
        batch_ref = (
            CountLoadBatch.objects.select_for_update()
            .filter(id=batch_id, cycle=active_cycle_ref, cycle__plant=plant, upload_with_tag=False)
            .first()
        )
        if not batch_ref:
            messages.error(request, "Batch not found in the active cycle.")
            return redirect("count:count_upload")
        if batch_ref.status != "Imported":
            messages.error(request, "Only imported batches can be reversed.")
            return redirect("count:count_upload")
        sap_scope = _count_sap_scope(curr_user, plant)
        if sap_scope is not None and not batch_ref.sap_locations.issubset(sap_scope):
            messages.error(request, "This batch contains SAP Locations outside your approved scope.")
            return redirect("count:count_upload")

        count_records = CountRecord.objects.filter(batch=batch_ref)
        exception_records = CountIntakeException.objects.filter(batch=batch_ref)
        delete_variance_counts(count_records, active_cycle_ref, plant)

        tag_numbers = set()
        for records in (count_records, exception_records):
            tag_numbers.update(int(tag) for tag in records.exclude(tag_number="").values_list("tag_number", flat=True))
        tag_numbers = list(tag_numbers)
        for index in range(0, len(tag_numbers), 500):
            CycleTagDetail.objects.filter(tag_number__in=tag_numbers[index : index + 500]).update(
                count_record=None, exception_record=None, is_counted=False, updated_by=curr_user
            )
        count_records.delete()
        exception_records.delete()
        TempCountLoadDetail.objects.filter(batch=batch_ref).delete()
        batch_ref.status = "REVERSED"
        batch_ref.updated_by = curr_user
        batch_ref.updated_at = curr_time
        batch_ref.save(update_fields=["status", "updated_by", "updated_at"])
    messages.success(request, "Batch successfully revoked.")
    return redirect("count:count_upload")
