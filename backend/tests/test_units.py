import asyncio
import uuid
from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import Outlet
from app.core.numbering import next_number
from app.core.permissions import DEFAULT_ROLES, PERMISSIONS, has_permission
from app.core.security import decrypt, encrypt, hash_secret, keyed_hash, verify_secret
from app.core.timeutil import business_date, business_day_bounds, financial_year
from app.db import get_sessionmaker


def test_permission_wildcards() -> None:
    assert has_permission(["*"], "billing.refund")
    assert has_permission(["billing.*"], "billing.refund")
    assert not has_permission(["billing.read"], "billing.refund")
    assert not has_permission(["billingx.*"], "billing.refund")


def test_default_roles_only_use_known_permissions() -> None:
    for _, perms in DEFAULT_ROLES.values():
        assert all(p == "*" or p in PERMISSIONS for p in perms)


def test_secret_helpers() -> None:
    hashed = hash_secret("1234")
    assert verify_secret(hashed, "1234") and not verify_secret(hashed, "4321")
    assert decrypt(encrypt("+919800000001")) == "+919800000001"
    assert keyed_hash("a") == keyed_hash("a") != keyed_hash("b")


def test_business_day_rolls_over_at_five() -> None:
    late = datetime(2026, 12, 16, 20, 30, tzinfo=UTC)  # 02:00 IST on the 17th
    assert business_date("Asia/Kolkata", late) == date(2026, 12, 16)
    morning = datetime(2026, 12, 16, 23, 30, tzinfo=UTC)  # 05:00 IST on the 17th
    assert business_date("Asia/Kolkata", morning) == date(2026, 12, 17)
    start, end = business_day_bounds("Asia/Kolkata", date(2026, 12, 16))
    assert (end - start).days == 1 and start.hour == 5


def test_financial_year() -> None:
    assert financial_year(date(2026, 3, 31)) == "2025-26"
    assert financial_year(date(2026, 4, 1)) == "2026-27"


async def test_numbering_is_gap_free_and_per_outlet(db: AsyncSession, outlet: Outlet) -> None:
    other = Outlet(code="OTHER", name="Other")
    db.add(other)
    await db.commit()
    assert [await next_number(db, outlet.id, "inv") for _ in range(3)] == [1, 2, 3]
    assert await next_number(db, other.id, "inv") == 1
    assert await next_number(db, outlet.id, "kot") == 1
    await db.commit()


async def test_numbering_under_concurrency(outlet: Outlet) -> None:
    async def take() -> int:
        async with get_sessionmaker()() as s:
            n = await next_number(s, outlet.id, "inv")
            await s.commit()
            return n

    numbers = await asyncio.gather(*[take() for _ in range(20)])
    assert sorted(numbers) == list(range(1, 21))
    assert isinstance(outlet.id, uuid.UUID)
