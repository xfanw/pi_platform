from io import BytesIO

from core.excel_file_handler.inventory_part import create_part_workbook
from core.excel_file_handler.inventory_sap_part import create_sap_part_workbook


def build_part_export_workbook(part_set):
    rows = part_set.values_list("part_number", "description", "price", "business_unit", "cs_part")
    values = ((*row[:4], "Yes" if row[4] else None) for row in rows.iterator())
    return _build_export_workbook(create_part_workbook(), values, "#,##0.00####")


def build_sap_part_export_workbook(line_set):
    rows = line_set.values_list("part__part_number", "sap_location__code", "quantity")
    workbook = create_sap_part_workbook()
    workbook.active.column_dimensions["C"].width = 30
    return _build_export_workbook(workbook, rows.iterator(), "#,##0.####", trim_whole_numbers=True)


def _build_export_workbook(workbook, rows, number_format, trim_whole_numbers=False):
    sheet = workbook.active
    for values in rows:
        sheet.append(values)
        for cell, value in zip(sheet[sheet.max_row], values):
            if isinstance(value, str):
                cell.data_type = "s"
        numeric_value = values[2]
        sheet.cell(sheet.max_row, 3).number_format = (
            "#,##0" if trim_whole_numbers and numeric_value == numeric_value.to_integral_value() else number_format
        )

    sheet.auto_filter.ref = f"A1:{sheet.cell(1, sheet.max_column).column_letter}{sheet.max_row}"
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
