import logging
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl.utils.exceptions import InvalidFileException

from access_control.app_functions import check_permission
from core.app_functions import http_excel
from core.constants import MAX_FILE_BYTES
from core.context_processors import get_basic_info
from core.excel_file_handler.sap_location import sap_location_excel_bytes, sap_location_upload_rows
from cycles.app_functions.cycle import add_sap_location_to_cycle
from site_setting.models import Plant, SAPLocation, TempSAPLocationDetail, TempSAPLocationMain
from site_setting.system_setting.sys_settings import SysSet

logger = logging.getLogger(__name__)
PERMISSION = "Setting.Plant Setup"


def _upload_context(request):
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return None
    can_act, message = check_permission(request.user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, f"You do not have permission to manage SAP Locations. {message}")
        return None
    return context


def _choices():
    settings = SysSet()
    return (
        settings.get_val("DEPARTMENTS"),
        settings.get_val("SAP_INVENTORY_TYPE"),
        settings.get_val("SAP_ENTRY_METHOD"),
    )


@login_required
def sap_location_template_download(request):
    context = _upload_context(request)
    if not context:
        return redirect("site_setting:plant_setup")
    return http_excel(sap_location_excel_bytes(*_choices()), f"{context['plant_ref'].code}_SAP_Locations")


@login_required
@require_POST
def sap_location_file_upload(request):
    context = _upload_context(request)
    if not context:
        return redirect("site_setting:plant_setup")
    uploaded_file = request.FILES.get("sap_location_file")
    if not uploaded_file or not uploaded_file.name.lower().endswith(".xlsx"):
        messages.error(request, "Choose a completed .xlsx workbook.")
        return redirect("site_setting:plant_setup")
    if uploaded_file.size > MAX_FILE_BYTES:
        messages.error(request, "The workbook cannot exceed 5 MB.")
        return redirect("site_setting:plant_setup")
    try:
        rows, file_record = sap_location_upload_rows(uploaded_file, context["plant_ref"], request.user, *_choices())
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("site_setting:plant_setup")
    except (BadZipFile, InvalidFileException, OSError, ParseError, KeyError, EOFError):
        logger.exception("Could not read SAP Location workbook")
        messages.error(request, "The workbook could not be read. Download the template and try again.")
        return redirect("site_setting:plant_setup")

    with transaction.atomic():
        batch = TempSAPLocationMain.objects.create(
            plant=context["plant_ref"],
            source_filename=uploaded_file.name[:255],
            file_record=file_record,
            status="Preview",
            row_count=len(rows),
            ready_count=sum(row.is_valid and not row.is_skipped for row in rows),
            error_count=sum(not row.is_valid for row in rows),
            skipped_row=sum(row.is_skipped for row in rows),
            created_by=request.user,
            updated_by=request.user,
        )
        for row in rows:
            row.batch = batch
        TempSAPLocationDetail.objects.bulk_create(rows)
    return redirect("site_setting:sap_location_batch", batch_id=batch.pk)


@login_required
def sap_location_batch(request, batch_id):
    context = _upload_context(request)
    if not context:
        return redirect("site_setting:plant_setup")
    batch = TempSAPLocationMain.objects.filter(pk=batch_id, plant=context["plant_ref"]).first()
    if not batch:
        messages.error(request, "Batch does not exist in this plant.")
        return redirect("site_setting:plant_setup")
    context["batch"] = batch
    context["rows"] = batch.rows.order_by("row_number")
    return render(request, "site_setting/sap_location_batch.html", context)


@login_required
@require_POST
def sap_location_batch_confirm(request, batch_id):
    context = _upload_context(request)
    if not context:
        return redirect("site_setting:plant_setup")
    plant = context["plant_ref"]
    try:
        with transaction.atomic():
            Plant.objects.select_for_update().get(pk=plant.pk)
            batch = TempSAPLocationMain.objects.select_for_update().filter(pk=batch_id, plant=plant).first()
            if not batch:
                messages.error(request, "Batch does not exist in this plant.")
                return redirect("site_setting:plant_setup")
            rows = list(batch.rows.order_by("row_number"))
            if batch.status != "Preview" or batch.error_count or not rows or any(not row.is_valid for row in rows):
                messages.error(request, "Only a valid, unconfirmed preview can be imported.")
                return redirect("site_setting:sap_location_batch", batch_id=batch_id)

            existing = {code.casefold() for code in SAPLocation.objects.filter(plant=plant).values_list("code", flat=True)}
            cycle = context["cycle_ref"]
            imported = 0
            newly_skipped = []
            for row in rows:
                if row.is_skipped:
                    continue
                if row.code.casefold() in existing:
                    row.is_skipped = True
                    newly_skipped.append(row)
                    continue
                location, created = SAPLocation.objects.get_or_create(
                    plant=plant,
                    code=row.code,
                    defaults={
                        "department": row.department,
                        "address": row.address,
                        "inventory_type": row.inventory_type,
                        "allowed_entry_methods": str(row.count_methods),
                        "file_record": batch.file_record,
                        "created_by": request.user,
                        "updated_by": request.user,
                    },
                )
                existing.add(row.code.casefold())
                if not created:
                    row.is_skipped = True
                    newly_skipped.append(row)
                    continue
                if cycle:
                    add_sap_location_to_cycle(cycle, location, request.user)
                imported += 1
            if newly_skipped:
                TempSAPLocationDetail.objects.bulk_update(newly_skipped, ["is_skipped"])
            batch.status = "Imported"
            batch.imported_count = imported
            batch.skipped_row = len(rows) - imported
            batch.confirmed_at = timezone.now()
            batch.confirmed_by = request.user
            batch.updated_by = request.user
            batch.save(
                update_fields=["status", "imported_count", "skipped_row", "confirmed_at", "confirmed_by", "updated_by", "updated_at"]
            )
    except DatabaseError:
        logger.exception("SAP Location import failed for batch %s", batch_id)
        messages.error(request, "The import failed; no locations were added. Please try again.")
        return redirect("site_setting:sap_location_batch", batch_id=batch_id)
    messages.success(request, f"Imported {imported} SAP Locations; skipped {len(rows) - imported} duplicates.")
    return redirect("site_setting:sap_location_batch", batch_id=batch_id)
