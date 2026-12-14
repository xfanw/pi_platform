from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from core.excel_file_handler._excel_helper_function import text_val
from core.models import PIFileSystem
from site_setting.models import SAPLocation, TempSAPLocationDetail

SAP_LOCATION_HEADERS = ("Ownership", "SAP Location", "Address / Building", "Inventory Type")


def sap_location_excel_bytes(departments, inventory_types, entry_methods):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "SAP Locations"
    sheet.append((*SAP_LOCATION_HEADERS, *entry_methods))
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="DDEEFF")
        cell.font = Font(bold=True, color="103B6D")
        cell.alignment = Alignment(horizontal="center")
    for column, width in zip("ABCD", (24, 22, 32, 22)):
        sheet.column_dimensions[column].width = width
    validation = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=False)
    validation.errorTitle = "Invalid count method"
    validation.error = "Select TRUE or FALSE."
    validation.showErrorMessage = True
    validation.errorStyle = "stop"
    sheet.add_data_validation(validation)
    for index in range(len(entry_methods)):
        column = get_column_letter(len(SAP_LOCATION_HEADERS) + index + 1)
        sheet.column_dimensions[column].width = 25
        validation.add(f"{column}2:{column}1048576")
    sheet.column_dimensions["B"].number_format = "@"
    sheet.freeze_panes = "A2"

    choices = workbook.create_sheet("Choices")
    choices.append(("Ownership", "Inventory Type", "Count Methods"))
    for column, values in enumerate((departments, inventory_types, entry_methods), start=1):
        for row, value in enumerate(values, start=2):
            choices.cell(row=row, column=column, value=value)
        choices.column_dimensions["ABC"[column - 1]].width = 30
    for name, source_column, target_column, values in (
        ("SAPOwnershipChoices", "A", "A", departments),
        ("SAPInventoryTypeChoices", "B", "D", inventory_types),
    ):
        defined_name = DefinedName(name=name)
        defined_name.value = f"'Choices'!${source_column}$2:${source_column}${max(2, len(values) + 1)}"
        workbook.defined_names[name] = defined_name
        dropdown = DataValidation(type="list", formula1=f"={name}", allow_blank=False)
        dropdown.errorTitle = "Invalid choice"
        dropdown.error = "Select a value from the list."
        dropdown.showErrorMessage = True
        dropdown.errorStyle = "stop"
        sheet.add_data_validation(dropdown)
        dropdown.add(f"{target_column}2:{target_column}1048576")
    choices["E1"] = "Enter TRUE or FALSE for each count method. Address is optional."
    choices["E2"] = "Enter SAP Location codes as text to preserve leading zeroes."
    choices.column_dimensions["E"].width = 85

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def sap_location_upload_rows(uploaded_file, plant, actor, departments, inventory_types, entry_methods):
    file_record = PIFileSystem.save_files(uploaded_file, actor.get_username(), "SAPLocationUpload", prefix="Upload")
    uploaded_file.seek(0)
    workbook = load_workbook(uploaded_file, read_only=True, data_only=True)
    try:
        if "SAP Locations" not in workbook.sheetnames:
            raise ValueError("The SAP Locations sheet is missing. Download the latest template.")
        values = workbook["SAP Locations"].iter_rows(values_only=True)
        headers = tuple(text_val(value) for value in next(values, ()))
        expected_headers = (*SAP_LOCATION_HEADERS, *entry_methods)
        if headers[: len(expected_headers)] != expected_headers or any(headers[len(expected_headers) :]):
            raise ValueError("The column headers do not match the current template. Download it again.")

        known_codes = {code.casefold() for code in SAPLocation.objects.filter(plant=plant).values_list("code", flat=True)}
        seen_codes = set()
        details = []
        for row_number, values in enumerate(values, start=2):
            cells = [text_val(value) for value in values]
            if not any(cells):
                continue
            cells += [""] * max(0, len(expected_headers) - len(cells))
            department, code, address, inventory_type = cells[: len(SAP_LOCATION_HEADERS)]
            code = code.upper()
            method_values = cells[len(SAP_LOCATION_HEADERS) : len(expected_headers)]
            methods = [method for method, value in zip(entry_methods, method_values) if value.casefold() == "true"]
            errors = []
            if not code or len(code) > 16:
                errors.append("SAP Location is required and must be at most 16 characters.")
            if any(cells[len(expected_headers) :]):
                errors.append("Unexpected data after the count method columns.")
            for method, value in zip(entry_methods, method_values):
                if value.casefold() not in ("true", "false"):
                    errors.append(f"{method} must be TRUE or FALSE.")
            duplicate = bool(code) and (code.casefold() in known_codes or code.casefold() in seen_codes)
            if code:
                seen_codes.add(code.casefold())
            if not duplicate:
                if not department or len(department) > 63 or department not in departments:
                    errors.append("Select a valid Ownership from the Choices sheet.")
                if len(address) > 160:
                    errors.append("Address / Building must be at most 160 characters.")
                if not inventory_type or len(inventory_type) > 15 or inventory_type not in inventory_types:
                    errors.append("Select a valid Inventory Type from the Choices sheet.")
                if len(str(methods)) > 255:
                    errors.append("Count Methods are too long.")
            details.append(
                TempSAPLocationDetail(
                    row_number=row_number,
                    code=code,
                    department=department,
                    address=address,
                    inventory_type=inventory_type,
                    count_methods=methods,
                    validation_errors=errors,
                    is_valid=not errors,
                    is_skipped=duplicate and not errors,
                )
            )
        if not details:
            raise ValueError("The workbook contains no SAP Location rows.")
        return details, file_record
    finally:
        workbook.close()
