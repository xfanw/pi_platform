from io import BytesIO
from openpyxl import Workbook
from openpyxl.formatting.rule import Rule
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.styles.numbers import NumberFormat
from openpyxl.utils import get_column_letter
from django.utils import timezone


def recount_export_excel_bytes(cycle, part, variances, counts):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Recount Sheet"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0

    widths = (20, 25, 20, 18, 19, 23, 19, 20, 21, 19, 20)
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    dark_fill = PatternFill("solid", fgColor="1F4E78")
    header_fill = PatternFill("solid", fgColor="D9E5F3")
    input_fill = PatternFill("solid", fgColor="FFF2CC")
    thin = Side(style="thin", color="B4C6D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    whole_quantity_format = "#,##0;[Red]-#,##0"
    fractional_quantity_format = "#,##0.####;[Red]-#,##0.####"
    money_format = "#,##0.00;[Red]-#,##0.00"

    def put(row, column, value):
        cell = sheet.cell(row, column, value)
        if isinstance(value, str):
            cell.data_type = "s"
        return cell

    def format_quantity(cell, value):
        cell.number_format = fractional_quantity_format if value is not None and value != int(value) else whole_quantity_format

    def section(row, title):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=11)
        cell = put(row, 1, title)
        cell.fill = dark_fill
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[row].height = 21

    def header(row, values):
        for column, value in enumerate(values, 1):
            cell = put(row, column, value)
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[row].height = 30

    def accuracy(book, count):
        if book == 0:
            return 0 if count else 1
        denominator = max(book, count)
        return abs(min(book, count)) / denominator if denominator else None

    sheet.merge_cells("A1:K1")
    title = put(1, 1, "Recount Sheet")
    title.font = Font(bold=True, size=16, color="FFFFFF")
    title.fill = dark_fill
    title.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 26

    for row, column, value in (
        (4, 1, "PI Cycle"),
        (4, 2, cycle.name),
        (4, 4, "P/N"),
        (4, 5, part.part_number),
        (4, 8, "Recount date"),
        (5, 1, "Plant"),
        (5, 2, cycle.plant.code),
        (5, 4, "Description"),
        (5, 5, part.description),
        (5, 8, "Recounted by"),
    ):
        cell = put(row, column, value)
        if column in (1, 4, 8):
            cell.font = Font(bold=True)
    sheet.merge_cells("E4:G4")
    sheet.merge_cells("E5:G5")
    sheet["E5"].alignment = Alignment(wrap_text=True, vertical="center")
    sheet["I4"].fill = input_fill
    sheet["I4"].number_format = "yyyy-mm-dd"
    sheet["I5"].fill = input_fill

    section(8, "1.  SUMMARY BY SAP LOCATION — before recount")
    header(
        9,
        (
            "SAP Location",
            "Ownership",
            "Type (TK/CS)",
            "Book Qty",
            "System Count Qty",
            "Variance Qty",
            "Variance Value",
            "Qty Accuracy",
        ),
    )

    total_book = total_count = total_variance = total_value = 0
    row = 10
    for variance in variances:
        total_book += variance.sap_quantity
        total_count += variance.count_quantity
        total_variance += variance.variance_quantity
        is_cs = variance.inventory_type == "CS"
        if not is_cs:
            total_value += variance.variance_value
        values = (
            variance.sap_code,
            variance.sap_department,
            variance.inventory_type,
            variance.sap_quantity,
            variance.count_quantity,
            variance.variance_quantity,
            "-" if is_cs else variance.variance_value,
            accuracy(variance.sap_quantity, variance.count_quantity),
        )
        for column, value in enumerate(values, 1):
            cell = put(row, column, value)
            cell.border = border
            if column in (4, 5, 6):
                format_quantity(cell, value)
            elif column == 7:
                cell.number_format = money_format
            elif column == 8:
                cell.number_format = "0.00%;[Red]-0.00%"
        row += 1

    for column, value in enumerate(
        ("Total", None, None, total_book, total_count, total_variance, total_value, accuracy(total_book, total_count)), 1
    ):
        cell = put(row, column, value)
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.border = border
        if column in (4, 5, 6):
            format_quantity(cell, value)
        elif column == 7:
            cell.number_format = money_format
        elif column == 8:
            cell.number_format = "0.00%;[Red]-0.00%"

    row += 3
    section(row, "2.  COUNT DETAIL — write the recount next to each record")
    row += 1
    header(
        row,
        (
            "SAP Location",
            "Location",
            "Sub Location",
            "Tag",
            "System Qty",
            "Counter",
            "Source",
            "Entered By",
            "Entered At",
            "Recount Qty",
            "Recounted By",
        ),
    )
    first_count_row = row + 1
    for count in counts:
        row += 1
        entered_at = count.entered_at
        if entered_at and timezone.is_aware(entered_at):
            entered_at = timezone.localtime(entered_at).replace(tzinfo=None)
        values = (
            count.sap_location.code,
            count.physical_location.name if count.physical_location else "",
            count.sub_location.name if count.sub_location else "",
            count.tag_number,
            count.quantity,
            count.counter_name,
            count.source,
            count.entered_by.username if count.entered_by else "",
            entered_at,
            None,
            None,
        )
        for column, value in enumerate(values, 1):
            cell = put(row, column, value)
            cell.border = border
            if column == 5 or column == 10:
                format_quantity(cell, value)
            elif column == 9:
                cell.number_format = "yyyy-mm-dd hh:mm"
            if column in (10, 11):
                cell.fill = input_fill

    if row >= first_count_row:
        sheet.conditional_formatting.add(
            f"J{first_count_row}:J{row}",
            Rule(
                type="expression",
                formula=[f"AND(ISNUMBER(J{first_count_row}),MOD(J{first_count_row},1)<>0)"],
                dxf=DifferentialStyle(numFmt=NumberFormat(numFmtId=164, formatCode=fractional_quantity_format)),
            ),
        )

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def capture_export_excel_bytes(capture):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"

    def append_row(sheet, values):
        sheet.append(values)
        for cell, value in zip(sheet[sheet.max_row], values):
            if isinstance(value, str):
                cell.data_type = "s"

    captured_at = capture.captured_at
    if timezone.is_aware(captured_at):
        captured_at = timezone.localtime(captured_at).replace(tzinfo=None)
    summary.merge_cells("A1:B1")
    summary["A1"] = f"Capture {capture.name}: {capture.cycle.name}"
    summary["A1"].font = Font(bold=True, size=14)
    summary["A1"].alignment = Alignment(horizontal="center", vertical="center")
    border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))

    sections = (
        (
            "Capture Details",
            (
                ("Capture", capture.name),
                ("Type", capture.capture_type),
                ("Plant", capture.cycle.plant.code),
                ("PI Cycle", capture.cycle.name),
                ("Captured", captured_at),
                ("Captured By", capture.captured_by.username),
                ("Note", capture.note),
            ),
        ),
        (
            "FII_OWNED (TK) Inventory",
            (
                ("Book Value", capture.tk_book_value),
                ("Count Value", capture.tk_count_value),
                ("Net Variance", capture.tk_variance_value),
                ("Variance Accuracy", capture.tk_variance_accuracy),
                ("Absolute Variance", capture.tk_absolute_variance),
                ("Absolute Variance Accuracy", capture.tk_absolute_variance_accuracy),
            ),
        ),
        (
            "CONSIGNED Inventory",
            (
                ("Average P/N Quantity Accuracy", capture.cs_average_pn_quantity_accuracy),
                ("Absolute Quantity Variance", capture.cs_absolute_quantity_variance),
            ),
        ),
    )
    row_number = 3
    for heading, rows in sections:
        summary.merge_cells(start_row=row_number, start_column=1, end_row=row_number, end_column=2)
        heading_cell = summary.cell(row_number, 1, heading)
        heading_cell.font = Font(bold=True, size=11)
        heading_cell.fill = PatternFill(start_color="B4C7E7", end_color="B4C7E7", fill_type="solid")
        row_number += 1
        for label, value in rows:
            _add_summary_row(summary, row_number, label, value, border)
            value_cell = summary.cell(row_number, 2)
            if isinstance(value, str):
                value_cell.data_type = "s"
            if "Accuracy" in label and value is not None:
                value_cell.number_format = '0.00"%"'
            elif label == "Captured":
                value_cell.number_format = "yyyy-mm-dd hh:mm"
            row_number += 1
        row_number += 1
    summary.column_dimensions["A"].width = 35
    summary.column_dimensions["B"].width = 40

    variance_sheet = workbook.create_sheet("Variance Detail")
    variance_fields = (
        ("P/N", "part_number"),
        ("Description", "description"),
        ("BU", "business_unit"),
        ("Ownership", "department"),
        ("SAP", "sap_location"),
        ("Type", "inventory_type"),
        ("MAP$", "moving_average_price"),
        ("Book Qty", "book_quantity"),
        ("Count Qty", "count_quantity"),
        ("Variance Qty", "variance_quantity"),
        ("Book Value", "book_value"),
        ("Count Value", "count_value"),
        ("Variance Value", "variance_value"),
        ("CS Qty Acc. (%)", "quantity_accuracy"),
        ("Resolution", "resolution_status"),
    )
    count_sheet = workbook.create_sheet("Count Results")
    count_fields = (
        ("Record ID", "source_count_record_id"),
        ("Source", "source"),
        ("SAP", "sap_location"),
        ("Location", "physical_location"),
        ("Sub Location", "sub_location"),
        ("Tag", "tag_number"),
        ("OriginalP/N", "original_part_number"),
        ("Current P/N", "effective_part_number"),
        ("Description", "description"),
        ("Original Qty", "original_quantity"),
        ("Current Qty", "effective_quantity"),
        ("Counter", "counter_name"),
        ("Entered By", "entered_by"),
        ("Entered At", "entered_at"),
        ("Corrected", "has_applied_correction"),
    )
    entered_index = next(index for index, (_, field) in enumerate(count_fields) if field == "entered_at")
    corrected_index = next(index for index, (_, field) in enumerate(count_fields) if field == "has_applied_correction")
    inventory_type_index = next(index for index, (_, field) in enumerate(variance_fields) if field == "inventory_type")
    accuracy_index = next(index for index, (_, field) in enumerate(variance_fields) if field == "quantity_accuracy")
    for sheet, fields, records in (
        (variance_sheet, variance_fields, capture.capture_lines),
        (count_sheet, count_fields, capture.capture_records),
    ):
        append_row(sheet, [heading for heading, _ in fields])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        for row in records.values_list(*(field for _, field in fields)).iterator():
            values = list(row)
            if sheet is variance_sheet and values[inventory_type_index] == "TK":
                values[accuracy_index] = None
            elif sheet is variance_sheet and values[inventory_type_index] == "CS" and values[accuracy_index] is not None:
                values[accuracy_index] = round(values[accuracy_index], 2)
            elif sheet is count_sheet:
                if values[entered_index] is not None and timezone.is_aware(values[entered_index]):
                    values[entered_index] = timezone.localtime(values[entered_index]).replace(tzinfo=None)
                values[corrected_index] = "Yes" if values[corrected_index] else "No"
            append_row(sheet, values)
            if sheet is variance_sheet and values[inventory_type_index] == "CS":
                sheet.cell(sheet.max_row, accuracy_index + 1).number_format = "0.00"
            elif sheet is count_sheet:
                sheet.cell(sheet.max_row, entered_index + 1).number_format = "yyyy-mm-dd hh:mm"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index in range(1, len(fields) + 1):
            sheet.column_dimensions[get_column_letter(index)].width = 18

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def variance_export_excel_bytes(excel_context, curr_var_set, tk_locations, cs_locations):
    """Generate Excel file for variance export with two sheets: Summary and Details"""

    workbook = Workbook()

    # Remove default sheet
    if "Sheet" in workbook.sheetnames:
        workbook.remove(workbook["Sheet"])

    # Create Summary Sheet
    _create_summary_sheet(workbook, excel_context)

    # Create Details Sheet
    _create_details_sheet(workbook, curr_var_set, tk_locations, cs_locations)

    # Write to bytes
    excel_bytes = BytesIO()
    workbook.save(excel_bytes)
    excel_bytes.seek(0)

    return excel_bytes.getvalue()


def _create_summary_sheet(workbook, excel_context):
    """Create summary sheet with high-level variance statistics"""

    ws = workbook.create_sheet("Summary", 0)

    # Define styles
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=12)
    section_fill = PatternFill(start_color="B4C7E7", end_color="B4C7E7", fill_type="solid")
    section_font = Font(bold=True, size=11)
    border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))

    row = 1

    # Title
    ws.merge_cells(f"A{row}:B{row}")
    title_cell = ws[f"A{row}"]
    title_cell.value = f"Variance Summary: {excel_context.get('cycle_name', '')}"
    title_cell.font = Font(bold=True, size=14)
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    row += 2

    # FII_OWNED (Traded Kept) Section
    ws.merge_cells(f"A{row}:B{row}")
    ws[f"A{row}"] = "FII_OWNED (TK) Inventory"
    ws[f"A{row}"].font = section_font
    ws[f"A{row}"].fill = section_fill
    row += 1

    _add_summary_row(ws, row, "Book Value", excel_context.get("tk_book_value", 0), border)
    row += 1
    _add_summary_row(ws, row, "Count Value", excel_context.get("tk_count_value", 0), border)
    row += 1
    _add_summary_row(ws, row, "Net Variance", excel_context.get("tk_net_val", 0), border)
    row += 1
    _add_summary_row(ws, row, "Variance Accuracy", f"{round(excel_context.get('tk_net_acc', 0), 2)}%", border)
    row += 1
    _add_summary_row(ws, row, "Absolute Variance", excel_context.get("tk_abs_val", 0), border)
    row += 1
    _add_summary_row(ws, row, "Absolute Variance Accuracy", f"{round(excel_context.get('tk_abs_acc', 0), 2)}%", border)
    row += 2

    # CONSIGNED Section
    ws.merge_cells(f"A{row}:B{row}")
    ws[f"A{row}"] = "CONSIGNED Inventory"
    ws[f"A{row}"].font = section_font
    ws[f"A{row}"].fill = section_fill
    row += 1

    _add_summary_row(ws, row, "Average P/N Quantity Accuracy", f"{round(excel_context.get('cs_avg_acc', 0), 2)}%", border)
    row += 1
    _add_summary_row(ws, row, "Absolute Quantity Variance", excel_context.get("cs_abs_qty", 0), border)

    # Set column widths
    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 25


def _add_summary_row(ws, row, label, value, border):
    """Add a row to summary sheet"""
    ws[f"A{row}"] = label
    ws[f"A{row}"].border = border
    ws[f"B{row}"] = value
    ws[f"B{row}"].border = border
    ws[f"B{row}"].alignment = Alignment(horizontal="right")


def _create_details_sheet(workbook, curr_var_set, tk_locations, cs_locations):
    """Create details sheet with variance matrix similar to live report"""

    from variance.app_functions.report import get_part_sap_matrix

    ws = workbook.create_sheet("Details", 1)

    # Define styles
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    section_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    section_font = Font(bold=True)
    border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right_align = Alignment(horizontal="right", vertical="center")

    row = 1

    # Get matrix data
    matrix_data = get_part_sap_matrix(curr_var_set, tk_locations, cs_locations)
    rows_data = matrix_data.get("rows", [])

    if not rows_data:
        ws[f"A{row}"] = "No variance data available"
        return

    # Title row
    ws.merge_cells(f"A{row}:H{row}")
    title_cell = ws[f"A{row}"]
    title_cell.value = "Variance Details Matrix"
    title_cell.font = Font(bold=True, size=12)
    title_cell.alignment = center_align
    row += 2

    # Determine column layout
    # Fixed columns: Part Number, Inventory Type, Resolution Status
    # Then TK locations columns, TK totals, CS locations columns, CS totals

    # Build header
    headers = ["Part Number", "Inventory Type", "Resolution Status"]

    # Add TK location headers
    for tk_loc in tk_locations:
        headers.append(f"TK {tk_loc['code']}")

    headers.extend(["TK Qty", "TK Value", "TK Abs Var"])

    # Add CS location headers
    for cs_loc in cs_locations:
        headers.append(f"CS {cs_loc['code']}")

    headers.extend(["CS Qty", "CS Abs Qty", "CS Accuracy %"])

    # Write headers
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = border
        cell.alignment = center_align if col == 1 else center_align

    row += 1

    # Write data rows
    for line in rows_data:
        part = line.get("part")
        part_number = part.part_number if part else "Unknown"

        col = 1
        ws.cell(row=row, column=col, value=part_number).border = border
        col += 1

        ws.cell(row=row, column=col, value=line.get("inventory_type", "")).border = border
        col += 1

        resolution = ws.cell(row=row, column=col, value=line.get("resolution_status", ""))
        resolution.border = border
        resolution.alignment = center_align
        col += 1

        # TK cells
        for tk_cell_val in line.get("tk_cells", []):
            cell = ws.cell(row=row, column=col, value=tk_cell_val if tk_cell_val != "-- --" else None)
            cell.border = border
            cell.alignment = right_align if isinstance(tk_cell_val, (int, float)) else center_align
            col += 1

        # TK totals
        has_tk = line.get("has_tk", True)
        for tk_total in [line.get("tk_var_qty"), line.get("tk_var_value"), line.get("tk_abs_var")]:
            cell = ws.cell(row=row, column=col, value=tk_total if has_tk else "-- --")
            cell.border = border
            cell.alignment = right_align
            col += 1

        # CS cells
        for cs_cell_val in line.get("cs_cells", []):
            cell = ws.cell(row=row, column=col, value=cs_cell_val if cs_cell_val != "-- --" else None)
            cell.border = border
            cell.alignment = right_align if isinstance(cs_cell_val, (int, float)) else center_align
            col += 1

        # CS totals
        cs_accuracy = line.get("cs_accuracy", 0)
        has_cs = line.get("has_cs", True)
        for cs_total in [line.get("cs_var_qty"), line.get("cs_abs_qty"), round(cs_accuracy, 2) if cs_accuracy else 0]:
            cell = ws.cell(row=row, column=col, value=cs_total if has_cs else "-- --")
            cell.border = border
            cell.alignment = right_align
            col += 1

        row += 1

    # Auto-fit columns
    for col_idx, header in enumerate(headers, 1):
        ws.column_dimensions[
            chr(64 + col_idx) if col_idx <= 26 else chr(64 + (col_idx - 1) // 26) + chr(65 + (col_idx - 1) % 26)
        ].width = 15
