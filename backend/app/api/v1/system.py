"""
System Diagnostics, Health Monitoring & one-click Upstox login.
"""

from urllib.parse import urlencode

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from app.core.config import settings
from app.providers.factory import get_market_data_provider
from app.providers.upstox import session_store
from app.providers.upstox.authentication import UpstoxAuthenticator

router = APIRouter(prefix="/system", tags=["System & Settings"])


class UpstoxAuthRequest(BaseModel):
    code: str


@router.get("/health")
async def get_system_health():
    provider = get_market_data_provider()
    provider_health = await provider.health_check()

    return {
        "status": "HEALTHY",
        "app_name": settings.APP_NAME,
        "app_env": settings.APP_ENV,
        "timezone": settings.TIMEZONE,
        "demo_mode": not settings.use_live_data,
        "provider_status": provider_health,
        "database": "CONNECTED",
        "paper_trading_active": True,
    }


@router.get("/upstox/status")
async def get_upstox_status():
    """What the dashboard needs to decide whether to show the Connect Upstox button."""
    session = session_store.load_valid()
    provider = get_market_data_provider()
    health = await provider.health_check() if settings.use_live_data else {}
    status = health.get("status")
    needs_login = settings.use_live_data and (not settings.get_upstox_token() or status == "TOKEN_INVALID")
    return {
        "live_mode": settings.use_live_data,
        "login_configured": settings.is_upstox_login_configured,
        "connected": bool(settings.get_upstox_token()) and status not in ("TOKEN_INVALID", "TOKEN_EXPIRED"),
        "needs_login": needs_login,
        "feed_connected": health.get("feed_connected", False),
        "user_name": session.get("user_name") if session else None,
        "expires_at": session.get("expires_at") if session else None,
        "login_path": "/api/v1/system/upstox/login",
    }


@router.get("/upstox/login")
async def start_upstox_login():
    """One click: sends the browser to the Upstox login page."""
    url = UpstoxAuthenticator().get_login_url()
    if not url:
        return HTMLResponse(
            "<h3>Upstox API key/secret not configured.</h3>"
            "<p>Set UPSTOX_APP_ENV_FILE (or UPSTOX_CLIENT_ID / UPSTOX_CLIENT_SECRET) in TradePilot's .env.</p>",
            status_code=500,
        )
    return RedirectResponse(url, status_code=302)


async def _finish_login(code: str) -> dict:
    result = await UpstoxAuthenticator().exchange_code_for_token(code)
    if result.get("success"):
        provider = get_market_data_provider()
        on_login = getattr(provider, "on_login", None)
        if on_login:
            on_login()
    return result


@router.get("/upstox/callback")
async def handle_upstox_redirect(code: str = Query(...)):
    """Upstox login lands here (via the frontend /callback); saves the session, returns to the dashboard."""
    result = await _finish_login(code)
    if result.get("success"):
        return RedirectResponse(f"{settings.FRONTEND_URL}/?upstox=connected", status_code=302)
    return RedirectResponse(
        f"{settings.FRONTEND_URL}/?{urlencode({'upstox': 'error', 'reason': str(result.get('error'))[:200]})}",
        status_code=302,
    )


@router.post("/upstox/callback")
async def handle_upstox_callback(req: UpstoxAuthRequest):
    return await _finish_login(req.code)


@router.post("/upstox/logout")
async def upstox_logout():
    session_store.clear()
    return {"success": True}


@router.get("/backup")
async def get_backup_status():
    """Daily OneDrive backup: where it goes and the last copy made."""
    from app.paper_trading.backup import daily_backup
    return dict(daily_backup.status(settings.ONEDRIVE_BACKUP_DIR), enabled=settings.ONEDRIVE_BACKUP_ENABLED,
                time=settings.BACKUP_TIME, keep_days=settings.BACKUP_KEEP_DAYS)


@router.post("/backup")
async def run_backup_now():
    """Copy the data folder to OneDrive now (same as the daily 15:45 run)."""
    import asyncio
    from fastapi import HTTPException
    from app.paper_trading.backup import daily_backup
    try:
        return await asyncio.get_running_loop().run_in_executor(
            None, daily_backup.run_now, settings.ONEDRIVE_BACKUP_DIR, settings.BACKUP_KEEP_DAYS)
    except (OSError, FileNotFoundError) as exc:
        raise HTTPException(status_code=500, detail=str(exc))
