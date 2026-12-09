"""FastAPI dependencies for anonymous browser-session ownership."""
from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException, Request

from backend.config.config import settings
from backend.sessions.store import BrowserSession, get_browser_session


def get_current_browser_session(request: Request) -> BrowserSession:
    session = get_browser_session(request.cookies.get(settings.session_cookie_name))
    if session is None:
        raise HTTPException(status_code=401, detail="Sesi browser tidak tersedia. Muat ulang aplikasi.")
    return session


def require_browser_session_write(
    request: Request,
    session: BrowserSession = Depends(get_current_browser_session),
) -> BrowserSession:
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Origin request tidak diizinkan.")
    supplied = request.headers.get("x-docuflow-csrf", "")
    if not supplied or not hmac.compare_digest(supplied, session.csrf_token):
        raise HTTPException(status_code=403, detail="Token keamanan request tidak valid. Muat ulang aplikasi.")
    return session
