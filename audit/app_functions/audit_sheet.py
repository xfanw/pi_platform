import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break
from openpyxl.utils import get_column_letter

from audit.app_functions.exclusions import eligible_audit_records


def build_audit_workbook(plan_ref):
    if plan_ref.rows_per_page < 1:
        raise ValueError("Audit plan rows per page must be greater than zero.")
    records = list(
        eligible_audit_records(plan_ref.records.filter(selected=True)).order_by(
            "auditor_number",
            "page_number",
            "sap_location__department",
            "sap_location_code",
            "physical_location_snapshot",
            "sub_location_snapshot",
            "part_number_snapshot",
            "id",
        )
    )
    include_sub_location = any((record.sub_location_snapshot or "").strip() for record in records)
    include_tag = any((record.tag_number_snapshot or "").strip() for record in records)
    all_headers = [
        "Page",
        "Auditor",
        "SAP Location",
        "Location",
        "Sub Location",
        "Tag",
        "Part No",
        "Count Qty",
        "Audit Qty",
        "Remark",
    ]
    all_widths = [13, 13, 18, 18, 18, 18, 18, 10, 10, 30]
    included_columns = [True, True, True, True, include_sub_location, include_tag, True, True, True, True]
    headers = [header for header, include in zip(all_headers, included_columns) if include]
    widths = [width for width, include in zip(all_widths, included_columns) if include]
    wb = Workbook()
    wb._named_styles["Normal"].font = Font(name="Arial Narrow", size=11)
    ws = wb.active
    ws.title = "Audit Sheet"
    blue = "0E3A6B"
    thin = Side(style="thin", color="9EABB9")
    saps = ", ".join(sorted({record.sap_location_code for record in records if record.sap_location_code}))
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    ws["A1"] = f"{saps} Audit Sheet - {plan_ref.name}"
    ws["A1"].data_type = "s"
    ws["A1"].font = Font(name="Arial Narrow", size=18, bold=True, color=blue)
    ws["A1"].alignment = Alignment(horizontal="center")
    ws["A2"], ws["E2"] = "Auditor", "Signature"
    ws.merge_cells("A3:D3")
    ws.merge_cells(start_row=3, start_column=5, end_row=3, end_column=len(headers))
    ws["A3"], ws["E3"] = f"Ownership: {plan_ref.department}", f"SAP: {saps}"
    for column, header in enumerate(headers, start=1):
        cell = ws.cell(4, column, header)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.font = Font(name="Arial Narrow", size=11, bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
    previous_page = None
    for row_number, record in enumerate(records, start=5):
        page = (record.auditor_number, record.page_number)
        if previous_page is not None and page != previous_page:
            ws.row_breaks.append(Break(id=row_number - 1))
        previous_page = page
        values = [
            record.page_number,
            record.auditor_number,
            record.sap_location_code,
            record.physical_location_snapshot,
            record.sub_location_snapshot,
            record.tag_number_snapshot,
            record.part_number_snapshot,
            record.count_quantity_snapshot,
            None,
            None,
        ]
        values = [value for value, include in zip(values, included_columns) if include]
        for column, value in enumerate(values, start=1):
            cell = ws.cell(row_number, column, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            cell.font = Font(name="Arial Narrow", size=11)
        count_quantity = record.count_quantity_snapshot
        ws.cell(row_number, headers.index("Count Qty") + 1).number_format = (
            "#,##0;[Red]-#,##0" if count_quantity == count_quantity.to_integral_value() else "#,##0.####;[Red]-#,##0.####"
        )
        ws.row_dimensions[row_number].height = 750 // plan_ref.rows_per_page
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.print_title_rows = "1:4"
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{len(records) + 4}"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.2, right=0.2, top=0.25, bottom=0.25, header=0.1, footer=0.1)
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "Page &[Page] of &[Pages]"
    ws.oddFooter.right.text = "PI Audit"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
