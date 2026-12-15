"""A small ESC/POS builder for 80mm thermal printers (42 columns).

Text goes out in code page 437. The rupee sign is not in it, so amounts print as "Rs".
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

ESC = b"\x1b"
GS = b"\x1d"
Align = Literal["left", "center", "right"]
_ALIGN = {"left": 0, "center": 1, "right": 2}


class Receipt:
    def __init__(self, width: int = 42) -> None:
        self.width = width
        self._buf = bytearray(ESC + b"@" + ESC + b"t\x00")  # reset, code page 437

    def _text(self, value: str) -> None:
        self._buf += value.encode("cp437", errors="replace")

    def align(self, where: Align) -> Receipt:
        self._buf += ESC + b"a" + bytes([_ALIGN[where]])
        return self

    def bold(self, on: bool = True) -> Receipt:
        self._buf += ESC + b"E" + bytes([int(on)])
        return self

    def big(self, on: bool = True) -> Receipt:
        """Double width and height."""
        self._buf += GS + b"!" + (b"\x11" if on else b"\x00")
        return self

    def line(self, value: str = "") -> Receipt:
        self._text(value)
        self._buf += b"\n"
        return self

    def rule(self, char: str = "-") -> Receipt:
        return self.line(char * self.width)

    def columns(self, left: str, right: str) -> Receipt:
        gap = max(self.width - len(left) - len(right), 1)
        return self.line(left[: self.width - len(right) - 1] + " " * gap + right)

    def wrapped(self, value: str, indent: int = 0) -> Receipt:
        room = max(self.width - indent, 10)
        words, current = value.split(), ""
        for word in words:
            if current and len(current) + 1 + len(word) > room:
                self.line(" " * indent + current)
                current = word
            else:
                current = f"{current} {word}".strip()
        if current:
            self.line(" " * indent + current)
        return self

    def cut(self) -> bytes:
        self._buf += b"\n\n\n" + GS + b"V\x42\x00"  # feed, then partial cut
        return bytes(self._buf)


def money(paise: int) -> str:
    return f"Rs {paise / 100:,.2f}"


def render_kot(
    *,
    outlet: str,
    station: str | None,
    table: int | None,
    number: int,
    when: datetime,
    items: list[dict[str, object]],
    note: str | None = None,
    reprint: bool = False,
) -> bytes:
    """A kitchen ticket: big table and order number, then each dish with its changes."""
    r = Receipt()
    r.align("center").bold().line(outlet)
    r.line(f"KITCHEN{' - ' + station if station else ''}{' (REPRINT)' if reprint else ''}")
    r.bold(False).rule("=")
    r.big().bold().line(f"Table {table}" if table else "No table")
    r.line(f"Order #{number}")
    r.big(False).bold(False).align("left")
    r.line(when.strftime("%d %b %Y  %H:%M")).rule()
    for it in items:
        label = f"{it['quantity']} x {it['name']}"
        if it.get("variant_name"):
            label += f" ({it['variant_name']})"
        r.bold().big().wrapped(label[: r.width // 2 * 3]).big(False).bold(False)
        for mod in it.get("modifiers", []):  # type: ignore[attr-defined]
            r.wrapped(f"+ {mod['name']}", indent=3)
        if it.get("note"):
            r.bold().wrapped(f"** {it['note']}", indent=3).bold(False)
    if note:
        r.rule().wrapped(f"Order note: {note}")
    return r.cut()


def render_bill(bill: object, items: list[object], table: int | None) -> bytes:
    """A customer bill with the GST breakup. `bill` and `items` are billing rows."""
    seller = getattr(bill, "seller", {}) or {}
    r = Receipt()
    r.align("center").bold().line(str(seller.get("trade_name") or seller.get("name") or ""))
    r.bold(False)
    if seller.get("address"):
        r.wrapped(str(seller["address"]))
    if seller.get("gstin"):
        r.line(f"GSTIN {seller['gstin']}")
    r.rule("=").bold().line("TAX INVOICE").bold(False).align("left")
    r.columns(f"No {getattr(bill, 'invoice_number', '')}", f"Table {table or '-'}")
    issued = getattr(bill, "issued_at", None)
    if issued:
        r.line(issued.strftime("%d %b %Y  %H:%M"))
    r.rule()
    for it in items:
        qty, name = getattr(it, "quantity", 1), str(getattr(it, "name", ""))
        r.wrapped(f"{qty} x {name}")
        r.columns("", money(getattr(it, "gross", 0)))
    r.rule()
    r.columns("Subtotal", money(getattr(bill, "net", 0)))
    if getattr(bill, "discount", 0):
        r.columns("Discount", "-" + money(bill.discount))  # type: ignore[attr-defined]
    if getattr(bill, "service_charge", 0):
        r.columns("Service charge", money(bill.service_charge))  # type: ignore[attr-defined]
    r.columns("CGST", money(getattr(bill, "cgst", 0)))
    r.columns("SGST", money(getattr(bill, "sgst", 0)))
    if getattr(bill, "round_off", 0):
        r.columns("Round off", money(bill.round_off))  # type: ignore[attr-defined]
    r.rule().bold().big().columns("TOTAL", money(getattr(bill, "total", 0))).big(False).bold(False)
    r.align("center").line().line("Thank you for dining with us")
    return r.cut()
