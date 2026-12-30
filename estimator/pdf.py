"""Renders an Estimate as a one-page PDF."""

from datetime import date

from fpdf import FPDF

from .pricing import Estimate

BUSINESS_NAME = "Example Landscaping Co."  # made up; change to your own business name


def _latin1(text: str) -> str:
    """The built-in PDF fonts only cover Latin-1; replace anything else."""
    return text.encode("latin-1", "replace").decode("latin-1")


def _fmt(amount) -> str:
    return f"-${-amount:,.2f}" if amount < 0 else f"${amount:,.2f}"


def render_pdf(est: Estimate, estimate_date: date | None = None) -> bytes:
    estimate_date = estimate_date or date.today()
    pdf = FPDF(format="letter")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    pdf.set_margins(18, 18, 18)

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, _latin1(BUSINESS_NAME), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 6, f"Estimate - {estimate_date:%B %d, %Y}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(6)

    if est.inputs.customer or est.inputs.address:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 6, "Prepared for", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        for line in (est.inputs.customer, est.inputs.address):
            if line:
                pdf.cell(0, 6, _latin1(line), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, _latin1(est.job.name), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Line items
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(240, 240, 240)
    pdf.cell(40, 8, "Item", fill=True)
    pdf.cell(104, 8, "Details", fill=True)
    pdf.cell(36, 8, "Amount", fill=True, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for line in est.lines:
        y = pdf.get_y()
        pdf.set_xy(58, y)
        pdf.multi_cell(104, 6, _latin1(line.detail))
        row_bottom = pdf.get_y()
        pdf.set_xy(18, y)
        pdf.cell(40, 6, _latin1(line.label))
        pdf.set_xy(162, y)
        pdf.cell(36, 6, _fmt(line.amount), align="R")
        pdf.set_y(max(row_bottom, y + 6) + 1)

    pdf.ln(2)
    pdf.line(18, pdf.get_y(), 198, pdf.get_y())
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(144, 8, "Total")
    pdf.cell(36, 8, _fmt(est.total), align="R", new_x="LMARGIN", new_y="NEXT")
    if est.inputs.cash_discount:
        pdf.set_font("Helvetica", "", 11)
        pct = round(est.inputs.cash_discount * 100)
        pdf.cell(144, 7, f"Cash price ({pct}% off)")
        pdf.cell(36, 7, _fmt(est.cash_price), align="R", new_x="LMARGIN", new_y="NEXT")

    if est.inputs.notes:
        pdf.ln(6)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 6, "Notes", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, _latin1(est.inputs.notes))

    pdf.ln(8)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(110, 110, 110)
    pdf.multi_cell(
        0, 5,
        "Price includes labor, materials, equipment and cleanup unless noted. "
        "Estimate valid for 30 days.",
    )
    return bytes(pdf.output())
