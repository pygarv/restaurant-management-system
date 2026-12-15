"""Print queue API: staff tools and the agent that runs at the outlet."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.auth import Device_, require
from app.core.errors import Forbidden, NotFound
from app.core.principals import StaffPrincipal
from app.db import SessionDep
from app.orders import service as orders
from app.printing import escpos, service
from app.printing import schemas as s
from app.printing.models import PrintJob

router = APIRouter(tags=["printing"])

Manager = Annotated[StaffPrincipal, Depends(require("print.manage"))]
Writer = Annotated[StaffPrincipal, Depends(require("orders.write"))]


async def _job(session: SessionDep, outlet_id: uuid.UUID, job_id: uuid.UUID) -> PrintJob:
    job = await session.get(PrintJob, job_id)
    if job is None or job.outlet_id != outlet_id:
        raise NotFound("Print job not found")
    return job


@router.get("/print/jobs")
async def list_jobs(
    session: SessionDep,
    p: Manager,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[s.PrintJobOut]:
    q = select(PrintJob).where(PrintJob.outlet_id == p.outlet_id)
    if status:
        q = q.where(PrintJob.status == status)
    rows = await session.scalars(q.order_by(PrintJob.created_at.desc()).limit(limit))
    return [s.PrintJobOut.model_validate(r) for r in rows]


@router.post("/print/jobs/{job_id}/retry")
async def retry_job(job_id: uuid.UUID, session: SessionDep, p: Manager) -> s.PrintJobOut:
    job = await _job(session, p.outlet_id, job_id)
    await service.retry(session, job)
    return s.PrintJobOut.model_validate(job)


@router.post("/print/test", status_code=201)
async def test_print(data: s.TestPrintIn, session: SessionDep, p: Manager) -> s.PrintJobOut:
    r = escpos.Receipt()
    r.align("center").bold().line("PRINTER TEST").bold(False).rule()
    r.line(datetime.now().strftime("%d %b %Y %H:%M")).line("If you can read this, it works.")
    job = await service.enqueue(
        session,
        p.outlet_id,
        kind="test",
        title="Test print",
        payload=r.cut(),
        printer_name=data.printer_name,
    )
    return s.PrintJobOut.model_validate(job)


@router.post("/orders/{order_id}/reprint-kot", status_code=201)
async def reprint_kot(order_id: uuid.UUID, session: SessionDep, p: Writer) -> list[s.PrintJobOut]:
    order = await orders.get_order(session, p.outlet_id, order_id)
    items = [i for i in await orders.load_items(session, order.id) if i.status != "cancelled"]
    jobs = await service.kitchen_tickets(session, order, items, reprint=True)
    return [s.PrintJobOut.model_validate(j) for j in jobs]


# ---- agent -------------------------------------------------------------------------------------


def _agent(device: Device_) -> Device_:
    if device.kind != "printer_agent":
        raise Forbidden("This device is not a print agent")
    return device


@router.get("/print/agent/jobs")
async def agent_claim(
    session: SessionDep, device: Device_, limit: Annotated[int, Query(ge=1, le=20)] = 5
) -> list[s.AgentJob]:
    _agent(device)
    jobs = await service.claim(session, device.outlet_id, limit)
    return [
        s.AgentJob(
            id=j.id,
            kind=j.kind,
            printer_name=j.printer_name,
            data_base64=base64.b64encode(j.payload).decode(),
        )
        for j in jobs
    ]


@router.post("/print/agent/jobs/{job_id}/result")
async def agent_result(
    job_id: uuid.UUID, data: s.JobResult, session: SessionDep, device: Device_
) -> s.PrintJobOut:
    _agent(device)
    job = await _job(session, device.outlet_id, job_id)
    await service.report(session, job, data.ok, data.error)
    return s.PrintJobOut.model_validate(job)
