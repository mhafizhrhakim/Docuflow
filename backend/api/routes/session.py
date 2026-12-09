"""Anonymous browser-session bootstrap; no login, signup, account, or roles."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend.config.config import settings
from backend.sessions.dependencies import require_browser_session_write
from backend.sessions.store import BrowserSession, get_or_create_browser_session, revoke_browser_session

router = APIRouter(tags=["session"])


@router.get("/session")
def bootstrap_browser_session(request: Request, response: Response) -> dict[str, object]:
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Origin request tidak diizinkan.")
    raw_token, session, created = get_or_create_browser_session(
        request.cookies.get(settings.session_cookie_name)
    )
    if created:
        response.set_cookie(
            key=settings.session_cookie_name,
            value=raw_token,
            max_age=settings.session_ttl_seconds,
            httponly=True,
            secure=settings.session_cookie_secure,
            samesite=settings.session_cookie_samesite,
            path="/",
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        "session_ready": True,
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
        "login_required": False,
    }


@router.post("/session/end")
def end_browser_session(
    response: Response,
    session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, bool]:
    revoke_browser_session(session.session_hash)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"session_ended": True}
