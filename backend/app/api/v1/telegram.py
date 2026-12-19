"""Telegram bot card on the dashboard: status, pairing code, which alerts to send, a test message."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.notify.telegram import telegram_bot

router = APIRouter(prefix="/telegram", tags=["Telegram"])


class TokenBody(BaseModel):
    token: str


class AlertSwitch(BaseModel):
    key: str
    on: bool


@router.get("")
async def telegram_status():
    return telegram_bot.status()


@router.post("/alerts")
async def telegram_alerts(body: AlertSwitch):
    try:
        telegram_bot.set_alert(body.key, body.on)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return telegram_bot.status()


@router.post("/token")
async def telegram_token(body: TokenBody):
    """Save the bot token from @BotFather in .env and start the bot. The token is never sent back or logged."""
    try:
        await telegram_bot.set_token(body.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return telegram_bot.status()


@router.post("/panels")
async def telegram_panels(body: AlertSwitch):
    try:
        telegram_bot.set_panel(body.key, body.on)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return telegram_bot.status()


@router.post("/test")
async def telegram_test():
    if not telegram_bot.paired:
        raise HTTPException(status_code=400, detail="Not paired yet: send /pair <code> to the bot first")
    from app.notify.telegram import HELP
    telegram_bot.send("<b>[TradePilot]</b>\n🔔 Test: alerts reach this chat. Each alert starts with the system it is from, "
                      "e.g. [NIFTY EMA/SMA Cross], [MCX EMA Cross], [USD Index · Gold].")
    telegram_bot.send(HELP)
    return {"message": "Test message sent"}


@router.post("/unpair")
async def telegram_unpair():
    telegram_bot.unpair()
    return telegram_bot.status()
