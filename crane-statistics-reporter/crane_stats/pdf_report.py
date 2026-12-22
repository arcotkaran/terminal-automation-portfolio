"""PDF report: a fleet summary page, then one page per complete crane."""

from fpdf import FPDF

FONT = "Helvetica"
COLUMN_GAP = 6


class _Report(FPDF):
    def __init__(self, generated):
        super().__init__(format="A4")
        self.generated = generated
        self.set_title("Crane Statistics Report")

    def header(self):
        self.set_font(FONT, "B", 13)
        self.cell(0, 7, "Crane Statistics Report", align="C", new_x="LMARGIN", new_y="NEXT")
        self.set_font(FONT, "", 9)
        self.cell(0, 6, f"Generated {self.generated:%Y-%m-%d %H:%M} UTC", align="C", new_x="LMARGIN", new_y="NEXT")
        self.ln(4)

    def footer(self):
        self.set_y(-15)
        self.set_font(FONT, "I", 8)
        self.cell(0, 10, f"Page {self.page_no()} of {{nb}}", align="C")

    def heading(self, text):
        self.set_font(FONT, "B", 14)
        self.cell(0, 9, text, new_x="LMARGIN", new_y="NEXT")

    def note(self, text):
        self.set_font(FONT, "", 9)
        self.multi_cell(0, 5, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def grid_row(self, x, cells, widths, aligns, bold=False, fill=False):
        self.set_x(x)
        self.set_font(FONT, "B" if bold else "", 9)
        for text, width, align in zip(cells, widths, aligns):
            self.cell(width, 6.5, text, border=1, align=align, fill=fill)
        self.ln()


def _format_value(value):
    if value is None:
        return "N/A"
    return f"{value:,}"


def _summary_page(pdf, tables, max_missing):
    pdf.add_page()
    pdf.heading("Fleet summary")
    complete = sum(t.complete for t in tables)
    pdf.note(
        f"{complete} of {len(tables)} cranes are complete (at most {max_missing} counters missing). "
        "Only complete cranes have a page in this file. The Excel report covers every crane."
    )
    widths, aligns = [35, 30, 25, 25, 50], "LLRRR"
    pdf.set_fill_color(221, 230, 237)
    pdf.grid_row(pdf.l_margin, ["Crane", "Status", "Found", "Missing", "Last reading (UTC)"], widths, aligns, True, True)
    pdf.set_fill_color(252, 228, 214)
    for t in tables:
        last = f"{t.last_reading:%Y-%m-%d %H:%M:%S}" if t.last_reading else "N/A"
        pdf.grid_row(
            pdf.l_margin, [t.crane, t.status, str(t.found), str(t.missing), last],
            widths, aligns, fill=not t.complete,
        )


def _crane_page(pdf, table):
    pdf.add_page()
    pdf.heading(table.crane)
    pdf.note(f"Last reading {table.last_reading:%Y-%m-%d %H:%M:%S} UTC. Counters missing: {table.missing}.")

    # Two columns side by side keep a crane on a single page.
    half = (len(table.rows) + 1) // 2
    column = (pdf.epw - COLUMN_GAP) / 2
    widths, aligns = [column - 42, 27, 15], "LRL"
    top = pdf.get_y()
    for index, rows in enumerate((table.rows[:half], table.rows[half:])):
        if not rows:
            continue
        x = pdf.l_margin + index * (column + COLUMN_GAP)
        pdf.set_y(top)
        pdf.set_fill_color(221, 230, 237)
        pdf.grid_row(x, ["Counter", "Value", "Unit"], widths, aligns, True, True)
        pdf.set_fill_color(252, 228, 214)
        for row in rows:
            pdf.grid_row(x, [row.label, _format_value(row.value), row.unit], widths, aligns, fill=row.value is None)


def write_pdf(path, tables, max_missing, generated):
    pdf = _Report(generated)
    _summary_page(pdf, tables, max_missing)
    for table in tables:
        if table.complete:
            _crane_page(pdf, table)
    pdf.output(str(path))
