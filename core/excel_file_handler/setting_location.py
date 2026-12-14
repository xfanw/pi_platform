from collections import Counter
from io import BytesIO

from django.db.models.functions import Concat
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from django.db import transaction
from django.db.models import F, Value

from core.app_functions import clean_errors
from core.constants import MAX_FILE_BYTES, LOC_HEADERS, SUB_LOC_HEADERS
from core.excel_file_handler._excel_helper_function import gen_dv_list, text_val


def location_excel_bytes(plant):
    from site_setting.models import SAPLocation

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Locations"
    sheet.append(LOC_HEADERS)

    fill = PatternFill("solid", fgColor="DDEEFF")
    for cell in sheet[1]:
        cell.fill = fill
        cell.font = Font(bold=True, color="103B6D")
        cell.alignment = Alignment(horizontal="center")
    widths = [30, 30]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:B{sheet.max_row}"

    sap_locations = list(
        SAPLocation.objects.filter(plant=plant, is_active=True)
        .annotate(sap_code=Concat(F("code"), Value("_"), F("department")))
        .values_list("sap_code", flat=True)
    )

    dv_category = gen_dv_list(sap_locations, allow_all=False)
    sheet.add_data_validation(dv_category)

    for row in range(2, 500):
        sheet[f"A{row}"] = ""
        dv_category.add(sheet[f"A{row}"])
    workbook.active = 0

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@transaction.atomic
def location_batch_upload(curr_file, sheet_name, *, plant, actor):
    from site_setting.models import TempLocationDetail, TempLocationMain, SAPLocation

    if not curr_file:
        return "error", "Choose a completed .xlsx file."
    if not curr_file.name.lower().endswith(".xlsx"):
        return "error", "The onboarding file must be an .xlsx workbook."
    if getattr(curr_file, "size", 0) > MAX_FILE_BYTES:
        return "error", "The onboarding workbook cannot exceed 5 MB."
    from core.models import PIFileSystem

    file_record = PIFileSystem.save_files(curr_file, actor.get_username(), "LocationUpload")
    curr_file.seek(0)
    try:
        workbook = load_workbook(curr_file, read_only=True, data_only=True)
    except Exception as e:
        return "error", f"The uploaded workbook could not be read. {clean_errors(e)}"

    loc_list = []

    if not sheet_name in workbook.sheetnames:
        workbook.close()
        return "error", f"Sheet name {sheet_name} does NOT exist, please download the latest template. "

    sheet = workbook[sheet_name]

    batch = TempLocationMain.objects.create(
        plant=plant,
        source_filename=curr_file.name[:255],
        file_record=file_record,
        created_by=actor,
        updated_by=actor,
    )
    rows = sheet.iter_rows(values_only=True)
    headers = tuple(text_val(value) for value in next(rows))
    if not headers == LOC_HEADERS:
        workbook.close()
        return "error", f"Headers do NOT match, please download the latest template. "

    sap_map = {}
    for sap in SAPLocation.objects.filter(plant=plant).order_by("pk"):
        sap_map.setdefault(sap.code, sap)

    row_number = 1
    for row in rows:
        row_number += 1
        if row[0] or row[1]:
            curr_error = []
            curr_valid = True
            curr_sap_id = text_val(row[0].split("_")[0]).strip().upper()
            curr_name = text_val(row[1]).strip()
            if not curr_sap_id:
                curr_valid = False
                curr_error.append("SAP ID cannot be empty. ")
            if not curr_name:
                curr_valid = False
                curr_error.append("Location Name cannot be empty. ")

            curr_sap_ref = sap_map.get(curr_sap_id)
            if not curr_sap_ref:
                curr_valid = False
                curr_error.append(f"SAP ({curr_sap_id}) does not exist in plant {plant.code}")

            loc_list.append(
                TempLocationDetail(
                    batch=batch,
                    plant=plant,
                    sap_location=curr_sap_ref if curr_sap_ref else None,
                    name=curr_name,
                    validation_errors=curr_error,
                    is_valid=curr_valid,
                    row_number=row_number,
                )
            )
    try:
        if not loc_list:
            batch.delete()
            return "error", "File is empty."
        TempLocationDetail.objects.bulk_create(loc_list)
    except Exception as e:
        return "error", f"Error batch onboarding, f{clean_errors(e)}"
    finally:
        workbook.close()

    return "success", batch


def _flag_duplicate_names(detail_model, batch):
    """Mark rows whose name repeats within the batch, using one read and one bulk write."""
    rows = list(detail_model.objects.filter(batch=batch))
    name_counts = Counter(row.name for row in rows)
    changed = []
    for row in rows:
        if name_counts[row.name] > 1:
            row.is_valid = False
            row.validation_errors.append("This location name is duplicated in this file. ")
            changed.append(row)
    if changed:
        detail_model.objects.bulk_update(changed, ["is_valid", "validation_errors"])

    error_count = sum(1 for row in rows if not row.is_valid)
    batch.row_count = len(rows)
    batch.ready_count = len(rows) - error_count
    batch.error_count = error_count
    batch.status = "Error" if error_count > 0 else "Preview"
    batch.save()


def location_batch_validate(batch):
    from site_setting.models import TempLocationDetail

    _flag_duplicate_names(TempLocationDetail, batch)
    return ""


def sub_location_excel_bytes(plant):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sub Locations"
    sheet.append(SUB_LOC_HEADERS)

    fill = PatternFill("solid", fgColor="DDEEFF")
    for cell in sheet[1]:
        cell.fill = fill
        cell.font = Font(bold=True, color="103B6D")
        cell.alignment = Alignment(horizontal="center")
    widths = [30, 30, 30]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:C{sheet.max_row}"

    workbook.active = 0

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@transaction.atomic
def sub_location_batch_upload(curr_file, sheet_name, *, plant, actor, allowed_sap_codes=None):
    from site_setting.models import TempSubLocationDetail, TempSubLocationMain, SAPLocation, PhysicalLocation

    if not curr_file:
        return "error", "Choose a completed .xlsx file."
    if not curr_file.name.lower().endswith(".xlsx"):
        return "error", "The onboarding file must be an .xlsx workbook."
    if getattr(curr_file, "size", 0) > MAX_FILE_BYTES:
        return "error", "The onboarding workbook cannot exceed 5 MB."
    from core.models import PIFileSystem

    file_record = PIFileSystem.save_files(curr_file, actor.get_username(), "SubLocationUpload")
    curr_file.seek(0)
    try:
        workbook = load_workbook(curr_file, read_only=True, data_only=True)
    except Exception as e:
        return "error", f"The uploaded workbook could not be read. {clean_errors(e)}"

    if sheet_name not in workbook.sheetnames:
        workbook.close()
        return "error", f"Sheet name {sheet_name} does NOT exist, please download the latest template. "

    sheet = workbook[sheet_name]
    rows = sheet.iter_rows(values_only=True)
    headers = tuple(text_val(value) for value in next(rows, ()))
    if headers != SUB_LOC_HEADERS:
        workbook.close()
        return "error", f"Headers do NOT match, please download the latest template. "

    sap_map = {}
    sap_labels = {}
    for sap in SAPLocation.objects.filter(plant=plant, is_active=True).order_by("pk"):
        if allowed_sap_codes is not None and sap.code not in allowed_sap_codes:
            continue
        sap_map.setdefault(sap.code.upper(), sap)
        sap_labels.setdefault(f"{sap.code}_{sap.department}".upper(), sap)
    physical_map = {}
    for physical in PhysicalLocation.objects.filter(plant=plant).order_by("pk"):
        physical_map.setdefault((physical.sap_location_id, physical.name), physical)

    parsed_rows = []
    for row_number, row in enumerate(rows, start=2):
        values = [text_val(value) for value in row[:3]]
        values += [""] * (3 - len(values))
        sap_code, physical_name, name = values
        if not any(values):
            continue
        errors = []
        sap = sap_map.get(sap_code.upper()) or sap_labels.get(sap_code.upper())
        if not sap_code:
            errors.append("SAP Location cannot be empty.")
        elif not sap:
            errors.append("SAP Location is inactive, unavailable, or outside your scope.")
        if not physical_name:
            errors.append("Location name cannot be empty.")
        elif len(physical_name) > 160:
            errors.append("Location name must be at most 160 characters.")
        if len(name) > 160:
            errors.append("Sub-location name must be at most 160 characters.")
        parsed_rows.append((row_number, sap, physical_name, name, errors))
    workbook.close()

    if not parsed_rows:
        return "error", "File is empty."
    batch = TempSubLocationMain.objects.create(
        plant=plant,
        source_filename=curr_file.name[:255],
        file_record=file_record,
        created_by=actor,
        updated_by=actor,
    )
    TempSubLocationDetail.objects.bulk_create(
        [
            TempSubLocationDetail(
                batch=batch,
                plant=plant,
                sap_location=sap,
                physical_location=physical_map.get((sap.pk, physical_name)) if sap else None,
                physical_location_name=physical_name[:160],
                name=name[:160],
                validation_errors=errors,
                is_valid=not errors,
                row_number=row_number,
            )
            for row_number, sap, physical_name, name, errors in parsed_rows
        ]
    )

    return "success", batch


def sub_location_batch_validate(batch):
    from site_setting.models import TempSubLocationDetail

    rows = list(TempSubLocationDetail.objects.filter(batch=batch).select_related("physical_location"))
    keys = [
        (
            row.sap_location_id or (row.physical_location.sap_location_id if row.physical_location_id else None),
            row.physical_location_name or (row.physical_location.name if row.physical_location_id else ""),
            row.name,
        )
        for row in rows
    ]
    counts = Counter(keys)
    changed = []
    for row, key in zip(rows, keys):
        if counts[key] > 1:
            row.is_valid = False
            row.validation_errors.append("This SAP location, location, and sub-location combination is duplicated in this file.")
            changed.append(row)
    if changed:
        TempSubLocationDetail.objects.bulk_update(changed, ["is_valid", "validation_errors"])
    batch.row_count = len(rows)
    batch.error_count = sum(not row.is_valid for row in rows)
    batch.ready_count = batch.row_count - batch.error_count
    batch.status = "Error" if batch.error_count else "Preview"
    batch.save()
    return ""
