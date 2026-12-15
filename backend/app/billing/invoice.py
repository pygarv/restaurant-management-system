"""Invoice PDF (A5) for a settled or issued bill."""

from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.billing.models import Bill, BillItem


def rupees(paise: int) -> str:
    return f"{paise / 100:,.2f}"


def render_invoice(bill: Bill, items: list[BillItem], table_number: int | None) -> bytes:
    styles = getSampleStyleSheet()
    seller = bill.seller or {}
    story: list[object] = [
        Paragraph(f"<b>{seller.get('name', '')}</b>", styles["Title"]),
    ]
    if seller.get("address"):
        story.append(Paragraph(str(seller["address"]), styles["Normal"]))
    if seller.get("gstin"):
        story.append(Paragraph(f"GSTIN: {seller['gstin']}", styles["Normal"]))
    story += [Spacer(1, 4 * mm), Paragraph("<b>Tax invoice</b>", styles["Heading3"])]
    issued = bill.issued_at.strftime("%d %b %Y %H:%M") if bill.issued_at else ""
    story.append(
        Paragraph(
            f"Invoice {bill.invoice_number} &nbsp; Table {table_number or '-'} &nbsp; {issued}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 3 * mm))
    rows: list[list[str]] = [["Item", "Qty", "Rate", "Amount"]]
    for it in items:
        rows.append([it.name, str(it.quantity), rupees(it.unit_price), rupees(it.gross)])
    story.append(Table(rows, colWidths=[60 * mm, 12 * mm, 22 * mm, 24 * mm], style=_grid()))
    story.append(Spacer(1, 3 * mm))
    totals: list[list[str]] = [["Subtotal", rupees(bill.net)]]
    if bill.discount:
        totals.append(["Discount", "-" + rupees(bill.discount)])
    if bill.service_charge:
        totals.append(["Service charge", rupees(bill.service_charge)])
    totals += [["CGST", rupees(bill.cgst)], ["SGST", rupees(bill.sgst)]]
    if bill.round_off:
        totals.append(["Round off", rupees(bill.round_off)])
    totals.append(["Total", rupees(bill.total)])
    story.append(Table(totals, colWidths=[96 * mm, 22 * mm], style=_totals()))
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A5, leftMargin=10 * mm, rightMargin=10 * mm).build(story)
    return buffer.getvalue()


def _grid() -> TableStyle:
    return TableStyle(
        [
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ]
    )


def _totals() -> TableStyle:
    return TableStyle(
        [
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.black),
        ]
    )
