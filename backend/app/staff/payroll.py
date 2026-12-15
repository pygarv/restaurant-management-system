"""Pay calculation, as pure functions, and the payslip PDF."""

from __future__ import annotations

import calendar
import io
from dataclasses import dataclass, field
from datetime import date, timedelta

from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.billing.calc import div_round


@dataclass
class PayInput:
    employment: str
    base_pay: int
    ot_multiplier_pct: int
    pf_bp: int
    pt_flat: int
    weekly_off: int | None
    joined_on: date | None
    left_on: date | None
    month_first: date
    today: date
    standard_day_minutes: int
    tips: int = 0
    present: dict[date, int] = field(default_factory=dict)  # day to worked minutes
    paid_leave: set[date] = field(default_factory=set)
    unpaid_leave: set[date] = field(default_factory=set)


def month_bounds(month: str) -> tuple[date, date]:
    year, mon = (int(x) for x in month.split("-"))
    first = date(year, mon, 1)
    return first, date(year, mon, calendar.monthrange(year, mon)[1])


def compute(inp: PayInput) -> dict[str, int]:
    last = month_bounds(inp.month_first.strftime("%Y-%m"))[1]
    days_in_month = last.day
    payable = absent = unpaid_leave = paid_leave = present = weekly_offs = 0
    regular = overtime = 0
    day = inp.month_first
    while day <= last:
        employed = (inp.joined_on is None or day >= inp.joined_on) and (
            inp.left_on is None or day <= inp.left_on
        )
        if employed:
            worked = inp.present.get(day)
            if worked is not None:
                present += 1
                payable += 1
                regular += min(worked, inp.standard_day_minutes)
                overtime += max(worked - inp.standard_day_minutes, 0)
            elif day > inp.today:
                payable += 1  # not over yet, so not counted against the person
            elif day in inp.unpaid_leave:
                unpaid_leave += 1
            elif day in inp.paid_leave:
                paid_leave += 1
                payable += 1
            elif inp.weekly_off is not None and day.weekday() == inp.weekly_off:
                weekly_offs += 1
                payable += 1
            else:
                absent += 1
        day += timedelta(days=1)
    if inp.employment == "hourly":
        base = div_round(inp.base_pay * regular, 60)
        ot_pay = div_round(inp.base_pay * overtime * inp.ot_multiplier_pct, 6000)
    else:
        base = div_round(inp.base_pay * payable, days_in_month)
        per_hour_x = inp.base_pay * 60  # monthly pay per day-minute, scaled to avoid fractions
        denominator = days_in_month * inp.standard_day_minutes * 60
        ot_pay = div_round(per_hour_x * overtime * inp.ot_multiplier_pct, denominator * 100)
    gross = base + ot_pay + inp.tips
    pf = div_round(base * inp.pf_bp, 10000)
    return {
        "days_in_month": days_in_month,
        "present_days": present,
        "paid_leave_days": paid_leave,
        "unpaid_leave_days": unpaid_leave,
        "weekly_off_days": weekly_offs,
        "absent_days": absent,
        "payable_days": payable,
        "worked_minutes": regular + overtime,
        "overtime_minutes": overtime,
        "base_pay": base,
        "overtime_pay": ot_pay,
        "tips": inp.tips,
        "gross": gross,
        "pf": pf,
        "professional_tax": inp.pt_flat,
        "deductions": pf + inp.pt_flat,
    }


def rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    return f"{sign}{abs(paise) / 100:,.2f}"


def render_payslip(
    employer: str,
    month: str,
    name: str,
    designation: str | None,
    figures: dict[str, int],
    adjustments: list[dict[str, object]],
    net: int,
) -> bytes:
    styles = getSampleStyleSheet()
    story: list[object] = [
        Paragraph(f"<b>{employer}</b>", styles["Title"]),
        Paragraph(f"Payslip for {month}", styles["Heading3"]),
        Paragraph(f"{name}{' - ' + designation if designation else ''}", styles["Normal"]),
        Spacer(1, 4 * mm),
    ]
    rows: list[list[str]] = [
        ["Days present", str(figures["present_days"])],
        ["Paid leave", str(figures["paid_leave_days"])],
        ["Unpaid leave and absent", str(figures["unpaid_leave_days"] + figures["absent_days"])],
        ["Payable days", f"{figures['payable_days']} of {figures['days_in_month']}"],
        ["Base pay", rupees(figures["base_pay"])],
        ["Overtime", rupees(figures["overtime_pay"])],
        ["Tips", rupees(figures["tips"])],
        ["Gross", rupees(figures["gross"])],
        ["Provident fund", "-" + rupees(figures["pf"])],
        ["Professional tax", "-" + rupees(figures["professional_tax"])],
    ]
    for adj in adjustments:
        rows.append([str(adj["label"]), rupees(int(str(adj["amount"])))])
    rows.append(["Net pay", rupees(net)])
    story.append(
        Table(
            rows,
            colWidths=[80 * mm, 38 * mm],
            style=TableStyle(
                [
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                    ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.black),
                ]
            ),
        )
    )
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A5, leftMargin=10 * mm, rightMargin=10 * mm).build(story)
    return buffer.getvalue()
