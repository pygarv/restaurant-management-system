"""Phone numbers: normalise to E.164, mask for display."""

from __future__ import annotations

import re

from app.core.errors import Unprocessable


def normalize_phone(raw: str, default_country: str = "91") -> str:
    cleaned = re.sub(r"[\s\-().]", "", raw.strip())
    if cleaned.startswith("+"):
        number = cleaned[1:]
    elif cleaned.startswith("00"):
        number = cleaned[2:]
    elif len(cleaned) == 11 and cleaned.startswith("0"):
        number = default_country + cleaned[1:]
    elif len(cleaned) == 10:
        number = default_country + cleaned
    else:
        number = cleaned
    if not number.isdigit() or not 8 <= len(number) <= 15:
        raise Unprocessable("Enter a valid phone number")
    if number.startswith("91") and (len(number) != 12 or number[2] not in "6789"):
        raise Unprocessable("Enter a valid Indian mobile number")
    return "+" + number


def mask_phone(e164: str) -> str:
    """+919812345412 becomes +91 98••• ••412."""
    if e164.startswith("+91") and len(e164) == 13:
        local = e164[3:]
        return f"+91 {local[:2]}••• ••{local[-3:]}"
    return e164[:3] + "•" * max(len(e164) - 6, 0) + e164[-3:]
