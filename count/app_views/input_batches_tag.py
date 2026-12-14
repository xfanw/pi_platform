from django.db import DatabaseError, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from audit.models import AuditCorrection, AuditRecord
from core._imports_for_views import *
from core.context_processors import get_basic_info
from core.excel_file_handler.count_batch_tag import count_batch_upload_tag, count_batch_validate_tag, count_excel_bytes_tag
from count.models import CountIntakeException, CountRecord, CycleTagDetail, TempCountLoadDetail, CountLoadBatch
from cycles.app_models.cycle_models import CycleSAPLocation, CycleSubLocation
from cycles.app_models.cycle_models import CyclePhysicalLocation
from cycles.app_models.cycle_tag_models import CycleTagRange
from variance.app_functions.variance import (
    delete_variance_counts,
    update_variance_counts,
)

PERMISSION = "Count.Result Upload with Tag"


def _count_sap_scope(user, plant):
    if is_global_manager(user) or is_plant_manager(user, plant):
        return None
    return my_sap_loc(user, plant)


@login_required
def count_upload_tag(request):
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
        return render(request, "count/batches_tag.html", context)

    sap_scope = _count_sap_scope(curr_user, plant)
    context["my_sap_loc"] = sorted(sap_scope) if sap_scope is not None else None

    context["batches"] = CountLoadBatch.objects.filter(cycle=active_cycle, upload_with_tag=True).order_by("-created_at")
    return render(request, "count/batches_tag.html", context)


@login_required
def count_template_download_tag(request):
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
    excel_file = count_excel_bytes_tag(plant)
    cycle_name = active_cycle_ref.name if active_cycle_ref else "no_active_cycle"
    return http_excel(excel_file, f"{plant.code}_Count_upload_Template_WITHTAG_{cycle_name}")


@login_required
def count_file_upload_tag(request):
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
        return redirect("count:count_upload_tag")

    try:
        status, msg = count_batch_upload_tag(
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
            return redirect("count:count_upload_tag")
        # TODO: Keep Log

        batch = msg
        count_batch_validate_tag(batch)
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
        return redirect("count:count_upload_tag")


@login_required
def count_batch_tag(request, batch_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view counter roster. {msg}"))
        return redirect("count:count_upload_tag")

    batch_ref = CountLoadBatch.objects.filter(id=batch_id, cycle__plant=plant).first()
    if not batch_ref:
        messages.error(request, "Batch does not exist.")
        return redirect("count:count_upload_tag")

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
        sap_codes = None
        if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
            sap_codes = my_sap_loc(curr_user, plant)
        for row in page.object_list:
            record = records_by_row.get(str(row.id))
            if record and (sap_codes is None or record.sap_location.code in sap_codes):
                row.imported_record = record
    context["batch"] = batch_ref
    context["filter_type"] = filter_type
    context["search"] = search
    context["total_count"] = all_rows.count()
    context["ready_count"] = all_rows.filter(is_valid=True).count()
    context["error_count"] = error_count
    return render(request, "count/batch_detail_tag.html", context)


@login_required
def count_batch_edit_imported_tag(request, item_id):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view counter roster. {msg}"))
        return redirect("count:count_upload_tag")

    active_cycle_ref = context["cycle_ref"]
    if not active_cycle_ref:
        messages.error(request, "No active cycle is available.")
        return redirect("count:count_upload_tag")

    upload_record = TempCountLoadDetail.objects.filter(pk=item_id).first()
    if not upload_record:
        messages.error(request, "The uploaded record was not found.")
        return redirect("count:count_upload_tag")

    count_record = CountRecord.objects.filter(batch=upload_record.batch, source_record_key=item_id).first()
    if not count_record:
        messages.error(request, "The corresponding count record was not found.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)
    post_data = request.GET

    sap_location = post_data.get("sap_location", "")
    quantity = post_data.get("quantity", "")
    sub_location = post_data.get("sub_location", "")
    tag_number = post_data.get("tag_number", "")
    physical_location = post_data.get("physical_location", "")
    if not sap_location or not quantity:
        messages.error(request, "SAP location and quantity are required.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)
    sap_ref = CycleSAPLocation.objects.filter(plan=plant, cycle=active_cycle_ref, sap_location__code=sap_location).first()
    if not sap_ref:
        messages.error(request, f"SAP location '{sap_location}' does not exist in current cycle.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)
    physical_location_ref = CyclePhysicalLocation.objects.filter(
        plan=plant, cycle=active_cycle_ref, physical_location__name=physical_location
    ).first()
    if not physical_location_ref:
        messages.error(request, f"Physical location '{physical_location}' does not exist in current cycle.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)
    sub_location_ref = CycleSubLocation.objects.filter(plan=plant, cycle=active_cycle_ref, sub_location__name=sub_location).first()
    if not sub_location_ref:
        messages.error(request, f"Sub location '{sub_location}' does not exist in current cycle.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)

    tag_range = CycleTagRange.objects.filter(plan=plant, cycle=active_cycle_ref, tag_number=tag_number).first()
    if not tag_range:
        messages.error(request, f"Tag number '{tag_number}' does not exist in current cycle.")
        return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)

    # sap_location = SAPLocation.objects.filter(code=).first()
    return redirect("count:count_batch_tag", batch_id=upload_record.batch.id)


@login_required
def count_batch_confirm_tag(request, batch_id):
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
        return redirect("count:count_upload_tag")
    new_records = []
    new_ex_records = []
    try:
        with transaction.atomic():
            batch_ref = (
                CountLoadBatch.objects.select_for_update().filter(id=batch_id, cycle=active_cycle_ref, cycle__plant=plant).first()
            )
            if not batch_ref:
                messages.error(request, "Batch does not exist in the active cycle.")
                return redirect("count:count_upload_tag")
            if batch_ref.status != "Preview" or batch_ref.error_count:
                messages.error(request, "Only a valid preview batch can be confirmed.")
                return redirect("count:count_batch_tag", batch_id=batch_ref.id)

            count_set = (
                TempCountLoadDetail.objects.filter(batch=batch_ref, is_valid=True)
                .select_related("part", "sap_location")
                .order_by("id")
            )
            sap_scope = _count_sap_scope(curr_user, plant)
            if sap_scope is not None and count_set.exclude(sap_location__code__in=sap_scope).exists():
                messages.error(request, "The batch contains SAP Locations outside your approved scope. No records were imported.")
                return redirect("count:count_batch_tag", batch_id=batch_ref.id)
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
def count_batch_revoke_tag(request, batch_id):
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

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create part lists. {msg}"))
        return redirect("count:count_upload_tag")

    with transaction.atomic():
        batch_ref = CountLoadBatch.objects.select_for_update().filter(id=batch_id, cycle=active_cycle_ref, cycle__plant=plant).first()
        if not batch_ref:
            messages.error(request, "Batch not found in the active cycle.")
            return redirect("count:count_upload_tag")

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
    return redirect("count:count_upload_tag")
