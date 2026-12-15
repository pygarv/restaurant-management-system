"""The print queue. The API renders bytes; the agent only moves them to the printer."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Station
from app.core import flags, hooks
from app.core.errors import Conflict
from app.core.models import Outlet
from app.core.realtime import emit
from app.db import utcnow
from app.floor.models import Table
from app.orders.models import Order, OrderItem
from app.printing import escpos
from app.printing.models import PrintJob

MAX_ATTEMPTS = 3
CLAIM_TIMEOUT = timedelta(seconds=60)


async def enqueue(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    *,
    kind: str,
    title: str,
    payload: bytes,
    printer_name: str | None = None,
    ref_id: uuid.UUID | None = None,
) -> PrintJob:
    job = PrintJob(
        outlet_id=outlet_id,
        kind=kind,
        title=title,
        payload=payload,
        printer_name=printer_name,
        ref_id=ref_id,
    )
    session.add(job)
    await session.flush()
    return job


async def claim(session: AsyncSession, outlet_id: uuid.UUID, limit: int) -> list[PrintJob]:
    """Hand queued jobs to the agent. Jobs claimed long ago and never reported are retried."""
    await requeue_stale(session, outlet_id)
    rows = (
        await session.scalars(
            select(PrintJob)
            .where(PrintJob.outlet_id == outlet_id, PrintJob.status == "queued")
            .order_by(PrintJob.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for job in rows:
        job.status = "printing"
        job.attempts += 1
        job.claimed_at = utcnow()
    return list(rows)


async def requeue_stale(session: AsyncSession, outlet_id: uuid.UUID) -> None:
    stale = await session.scalars(
        select(PrintJob).where(
            PrintJob.outlet_id == outlet_id,
            PrintJob.status == "printing",
            PrintJob.claimed_at < utcnow() - CLAIM_TIMEOUT,
        )
    )
    for job in stale:
        job.status = "queued" if job.attempts < MAX_ATTEMPTS else "failed"
        job.error = job.error or "Printer agent did not confirm"


async def report(session: AsyncSession, job: PrintJob, ok: bool, error: str | None) -> None:
    if job.status != "printing":
        raise Conflict("This job is not being printed")
    if ok:
        job.status, job.error, job.printed_at = "done", None, utcnow()
        return
    job.error = error or "Printer error"
    job.status = "queued" if job.attempts < MAX_ATTEMPTS else "failed"
    if job.status == "failed":
        await emit(
            session,
            job.outlet_id,
            f"outlet:{job.outlet_id}:alerts",
            "print.failed",
            {"job_id": str(job.id), "title": job.title},
        )
        await hooks.fire("print.failed", session, outlet_id=job.outlet_id, title=job.title)


async def retry(session: AsyncSession, job: PrintJob) -> None:
    if job.status not in {"failed", "done"}:
        raise Conflict("Only finished or failed jobs can be retried")
    job.status, job.attempts, job.error, job.printed_at = "queued", 0, None, None


# ---- kitchen tickets ---------------------------------------------------------------------------


async def kitchen_tickets(
    session: AsyncSession,
    order: Order,
    items: list[OrderItem],
    *,
    reprint: bool = False,
) -> list[PrintJob]:
    """One ticket per station, each sent to that station's printer."""
    outlet = await session.get(Outlet, order.outlet_id)
    table = await session.get(Table, order.table_id) if order.table_id else None
    by_station: dict[uuid.UUID | None, list[OrderItem]] = defaultdict(list)
    for item in items:
        by_station[item.station_id].append(item)
    stations = {
        s.id: s
        for s in await session.scalars(
            select(Station).where(Station.id.in_([k for k in by_station if k]))
        )
    }
    jobs = []
    for station_id, rows in by_station.items():
        station = stations.get(station_id) if station_id else None
        payload = escpos.render_kot(
            outlet=outlet.name if outlet else "",
            station=station.name if station else None,
            table=table.number if table else None,
            number=order.number,
            when=order.created_at,
            items=[
                {
                    "quantity": i.quantity,
                    "name": i.name,
                    "variant_name": i.variant_name,
                    "modifiers": i.modifiers,
                    "note": i.note,
                }
                for i in rows
            ],
            note=order.note,
            reprint=reprint,
        )
        title = f"KOT #{order.number}" + (f" {station.name}" if station else "")
        jobs.append(
            await enqueue(
                session,
                order.outlet_id,
                kind="kot",
                title=title,
                payload=payload,
                printer_name=station.printer_name if station else None,
                ref_id=order.id,
            )
        )
    return jobs


@hooks.on("order.accepted")
async def print_on_accept(
    session: AsyncSession, *, order: Order, items: list[OrderItem], **_: object
) -> None:
    if await flags.is_enabled(session, order.outlet_id, "printing"):
        await kitchen_tickets(session, order, items)
