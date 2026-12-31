"""Excel and PDF exporters for report results."""
from decimal import Decimal
from io import BytesIO
import re

from django.template.loader import render_to_string
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from weasyprint import HTML

from reports.services import fdatetime


NAVY = "0F2A43"
TEAL = "0F766E"
LIGHT = "EEF3F7"
BORDER = "D5DEE7"

THIN = Side(style="thin", color=BORDER)
BORDER_ALL = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _excel_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if value is None:
        return ""
    return value


def _display_length(value):
    if value is None:
        return 0
    if isinstance(value, float):
        return len(f"{value:,.2f}")
    if isinstance(value, Decimal):
        return len(f"{value:,.2f}")
    if isinstance(value, int):
        return len(f"{value:,}")
    return max((len(line) for line in str(value).splitlines()), default=0)


def export_xlsx(result):
    """Return an .xlsx workbook as bytes for a ReportResult."""
    wb = Workbook()
    ws = wb.active
    safe_title = re.sub(r"[\[\]:*?/\\]", "", result.title)[:31] or "Report"
    ws.title = safe_title

    ncols = max(len(result.columns), 2)
    # Title block
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    title_cell = ws.cell(row=1, column=1, value="MARANIA 360  |  " + result.title)
    title_cell.font = Font(bold=True, size=16, color="FFFFFF", name="Calibri")
    title_cell.fill = PatternFill("solid", fgColor=NAVY)
    title_cell.alignment = Alignment(vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[1].height = 30

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    subtitle_cell = ws.cell(row=2, column=1, value=result.subtitle or result.description)
    subtitle_cell.font = Font(size=10, color="334155", italic=True, name="Calibri")
    subtitle_cell.alignment = Alignment(vertical="center", horizontal="left", indent=1, wrap_text=True)
    ws.row_dimensions[2].height = 20

    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=ncols)
    generated_cell = ws.cell(
        row=3,
        column=1,
        value=f"Generated: {fdatetime(result.generated_at)}  |  Rows: {result.row_count}",
    )
    generated_cell.font = Font(size=9, color="64748B", name="Calibri")
    generated_cell.alignment = Alignment(vertical="center", horizontal="left", indent=1)

    # Header row
    header_row = 5
    for index, column in enumerate(result.columns, start=1):
        cell = ws.cell(row=header_row, column=index, value=column["label"])
        cell.font = Font(bold=True, color="FFFFFF", size=10, name="Calibri")
        cell.fill = PatternFill("solid", fgColor=TEAL)
        cell.alignment = Alignment(
            vertical="center", horizontal="right" if column.get("numeric") else "left", wrap_text=True
        )
        cell.border = BORDER_ALL
    ws.row_dimensions[header_row].height = 28

    # Data rows
    row_index = header_row + 1
    for row_values in result.rows:
        for col_index, (value, column) in enumerate(zip(row_values, result.columns), start=1):
            cell = ws.cell(row=row_index, column=col_index, value=_excel_value(value))
            numeric = column.get("numeric")
            if numeric:
                cell.alignment = Alignment(horizontal="right", vertical="top")
                if isinstance(value, int) and not isinstance(value, bool):
                    cell.number_format = "#,##0"
                elif isinstance(value, (float, Decimal)):
                    cell.number_format = "#,##0.00"
            else:
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            cell.font = Font(size=10, name="Calibri")
            cell.border = BORDER_ALL
        row_index += 1

    # Summary block
    row_index += 1
    ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=ncols)
    summary_title = ws.cell(row=row_index, column=1, value="Summary")
    summary_title.font = Font(bold=True, size=12, color=NAVY, name="Calibri")
    summary_title.fill = PatternFill("solid", fgColor=LIGHT)
    summary_title.alignment = Alignment(vertical="center", horizontal="left", indent=1)
    row_index += 1

    for label, value in result.summary:
        label_cell = ws.cell(row=row_index, column=1, value=label)
        label_cell.font = Font(bold=True, size=10, color="334155", name="Calibri")
        label_cell.fill = PatternFill("solid", fgColor=LIGHT)
        label_cell.border = BORDER_ALL
        value_cell = ws.cell(row=row_index, column=2, value=_excel_value(value))
        value_cell.font = Font(size=10, name="Calibri")
        value_cell.border = BORDER_ALL
        if isinstance(value, int) and not isinstance(value, bool):
            value_cell.number_format = "#,##0"
            value_cell.alignment = Alignment(horizontal="left")
        elif isinstance(value, (float, Decimal)):
            value_cell.number_format = "#,##0.00"
            value_cell.alignment = Alignment(horizontal="left")
        else:
            value_cell.alignment = Alignment(horizontal="left", wrap_text=True)
        if isinstance(value, str) and len(value) > 18 and ncols > 2:
            ws.merge_cells(start_row=row_index, start_column=2, end_row=row_index, end_column=min(ncols, 6))
        row_index += 1

    if result.notes:
        row_index += 1
        ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=ncols)
        notes_title = ws.cell(row=row_index, column=1, value="Notes")
        notes_title.font = Font(bold=True, size=10, color=NAVY, name="Calibri")
        row_index += 1
        for note in result.notes:
            ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=ncols)
            note_cell = ws.cell(row=row_index, column=1, value=f"• {note}")
            note_cell.font = Font(size=9, color="475569", name="Calibri")
            note_cell.alignment = Alignment(wrap_text=True, vertical="top")
            row_index += 1

    # Column widths
    for col_index, column in enumerate(result.columns, start=1):
        width = _display_length(column["label"])
        for row_values in result.rows:
            if col_index - 1 < len(row_values):
                width = max(width, _display_length(row_values[col_index - 1]))
        ws.column_dimensions[get_column_letter(col_index)].width = max(12, min(width + 2, 45))

    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    if result.rows:
        ws.auto_filter.ref = (
            f"A{header_row}:{get_column_letter(ncols)}{header_row + len(result.rows)}"
        )

    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def export_pdf(result):
    """Return a styled PDF document as bytes for a ReportResult."""
    html = render_to_string("reports/pdf.html", {"report": result})
    pdf = HTML(string=html).write_pdf()
    return pdf
