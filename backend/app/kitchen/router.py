from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import require
from app.core.principals import StaffPrincipal
from app.db import SessionDep
from app.kitchen import schemas as s
from app.kitchen import service
from app.orders import service as orders

router = APIRouter(prefix="/kitchen", tags=["kitchen"])

Reader = Annotated[StaffPrincipal, Depends(require("kitchen.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("kitchen.write"))]


@router.get("/board")
async def board(session: SessionDep, p: Reader, station_id: uuid.UUID | None = None) -> s.Board:
    return await service.board(session, p.outlet_id, station_id)


@router.post("/tickets/{order_id}/advance")
async def advance(
    order_id: uuid.UUID, data: s.AdvanceIn, session: SessionDep, p: Writer
) -> s.Board:
    order = await orders.get_order(session, p.outlet_id, order_id)
    await service.advance_ticket(
        session, p.outlet_id, order, data.to, data.station_id, f"staff:{p.user_id}"
    )
    return await service.board(session, p.outlet_id, data.station_id)


@router.get("/stats")
async def stats(session: SessionDep, p: Reader) -> list[s.StationStat]:
    return await service.stats(session, p.outlet_id)
