"""Excel report: a summary sheet, one sheet per crane and a run details sheet."""

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

HEADER_FILL = PatternFill("solid", fgColor="1F3A4D")
HEADER_FONT = Font(bold=True, color="FFFFFF")
WARNING_FILL = PatternFill("solid", fgColor="FCE4D6")
DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"
MISSING = "N/A"


def _add_sheet(book, title, header, rows, widths):
    sheet = book.create_sheet(title)
    sheet.append(header)
    for cell in sheet[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
    for row in rows:
        sheet.append(row)
    for column, width in zip("ABCDEFG", widths):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    return sheet


def write_excel(path, tables, run_details):
    """Write the workbook. `run_details` is a list of (item, value) pairs."""
    book = Workbook()
    book.remove(book.active)

    summary = _add_sheet(
        book, "Summary",
        ["Crane", "Status", "Counters found", "Counters missing", "Last reading (UTC)"],
        [[t.crane, t.status, t.found, t.missing, t.last_reading or MISSING] for t in tables],
        [14, 14, 16, 18, 22],
    )
    for table, cells in zip(tables, summary.iter_rows(min_row=2)):
        cells[4].number_format = DATE_FORMAT
        cells[4].alignment = Alignment(horizontal="right")
        if not table.complete:
            cells[1].fill = WARNING_FILL

    for table in tables:
        sheet = _add_sheet(
            book, table.crane,
            ["Counter", "Value", "Unit", "Last reading (UTC)"],
            [[r.label, MISSING if r.value is None else r.value, r.unit, r.timestamp or MISSING] for r in table.rows],
            [30, 14, 10, 22],
        )
        for row, cells in zip(table.rows, sheet.iter_rows(min_row=2)):
            cells[1].number_format = "#,##0" if isinstance(row.value, int) else "#,##0.0##"
            cells[3].number_format = DATE_FORMAT
            cells[1].alignment = cells[3].alignment = Alignment(horizontal="right")
            if row.value is None:
                for cell in cells:
                    cell.fill = WARNING_FILL

    details = _add_sheet(book, "Run details", ["Item", "Value"], run_details, [34, 70])
    for cells in details.iter_rows(min_row=2):
        cells[1].alignment = Alignment(horizontal="left")

    book.save(path)
