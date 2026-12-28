"""Arjun Options (Telegram) and Best in Business (WhatsApp) panels: a group's calls as paper trades on real prices.
Paper only, never sent to a broker."""

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.paper_trading.arjun_calls import ArjunCalls, arjun_calls, parse_time
from app.paper_trading.bib_calls import bib_calls
from app.providers.factory import get_market_data_provider


class Messages(BaseModel):
    text: str
    at: Optional[str] = None      # time of a message that carries none, e.g. 2026-12-24 12:45 (default: now)


def panel(prefix: str, calls: ArjunCalls) -> APIRouter:
    r = APIRouter(prefix=prefix, tags=[calls.name])

    @r.get("")
    async def snapshot():
        return await calls.snapshot(get_market_data_provider())

    @r.post("/messages")
    async def add_messages(body: Messages):
        try:
            return await asyncio.to_thread(calls.add, body.text, parse_time(body.at) if body.at else None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @r.delete("/calls/{call_id}")
    async def remove_call(call_id: str):
        try:
            return {"message": f"Removed {await asyncio.to_thread(calls.remove, call_id)}"}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    return r


router = APIRouter()
router.include_router(panel("/arjun", arjun_calls))
router.include_router(panel("/bib", bib_calls))
