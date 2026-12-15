"""Bill arithmetic in integer paise. Pure functions, no database.

Order of work: net price per line, then discount, then service charge, then GST on what is left.
Discount and service charge are shared over the lines in proportion to their value, using
largest-remainder rounding so the parts always add up to the whole.
"""

from __future__ import annotations

from dataclasses import dataclass


def div_round(a: int, b: int) -> int:
    """Integer division rounding half up, for non-negative numbers."""
    return (2 * a + b) // (2 * b)


def allocate(total: int, weights: list[int]) -> list[int]:
    """Split `total` over `weights` so the shares add up exactly."""
    weight_sum = sum(weights)
    if total == 0 or weight_sum == 0:
        return [0] * len(weights)
    shares = [total * w // weight_sum for w in weights]
    remainders = sorted(
        range(len(weights)), key=lambda i: (total * weights[i]) % weight_sum, reverse=True
    )
    for i in remainders[: total - sum(shares)]:
        shares[i] += 1
    return shares


@dataclass(frozen=True)
class LineIn:
    gross: int  # line total as priced on the menu
    rate_bp: int  # GST in basis points


@dataclass(frozen=True)
class LineOut:
    net: int
    discount: int
    service_charge: int
    taxable: int
    cgst: int
    sgst: int

    @property
    def total(self) -> int:
        return self.taxable + self.cgst + self.sgst


@dataclass(frozen=True)
class Totals:
    lines: list[LineOut]
    net: int
    discount: int
    service_charge: int
    taxable: int
    cgst: int
    sgst: int
    round_off: int
    total: int


def net_of_tax(gross: int, rate_bp: int, inclusive: bool) -> int:
    return div_round(gross * 10000, 10000 + rate_bp) if inclusive else gross


def compute(
    lines: list[LineIn],
    *,
    inclusive: bool = False,
    discount: int = 0,
    service_charge_bp: int = 0,
) -> Totals:
    nets = [net_of_tax(line.gross, line.rate_bp, inclusive) for line in lines]
    discounts = allocate(min(discount, sum(nets)), nets)
    bases = [n - d for n, d in zip(nets, discounts, strict=True)]
    charges = allocate(div_round(sum(bases) * service_charge_bp, 10000), bases)
    out: list[LineOut] = []
    for line, net, d, base, sc in zip(lines, nets, discounts, bases, charges, strict=True):
        taxable = base + sc
        half = div_round(taxable * line.rate_bp, 20000)
        out.append(LineOut(net, d, sc, taxable, half, half))
    exact = sum(x.total for x in out)
    total = div_round(exact, 100) * 100
    return Totals(
        lines=out,
        net=sum(nets),
        discount=sum(discounts),
        service_charge=sum(charges),
        taxable=sum(x.taxable for x in out),
        cgst=sum(x.cgst for x in out),
        sgst=sum(x.sgst for x in out),
        round_off=total - exact,
        total=total,
    )


def equal_parts(amount: int, parts: int) -> list[int]:
    """Split an amount into near-equal parts; the first parts carry the odd paise."""
    return allocate(amount, [1] * parts)
