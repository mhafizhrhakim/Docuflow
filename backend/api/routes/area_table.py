"""Table from an area the user selected on the PDF preview (v2.38)."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.engine.area_table import MAX_WORDS, build_area_table
from backend.sessions.dependencies import require_browser_session_write
from backend.sessions.store import BrowserSession

router = APIRouter(tags=["documents"])

_MAX_BODY_BYTES = 4 * 1024 * 1024


def _box(value: Any) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise HTTPException(status_code=400, detail="Area tabel tidak valid.")
    try:
        box = [float(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Area tabel tidak valid.") from exc
    if abs(box[2] - box[0]) < 2 or abs(box[3] - box[1]) < 2:
        raise HTTPException(status_code=400, detail="Area tabel terlalu kecil.")
    return box


@router.post("/documents/area-table")
async def area_table(
    request: Request,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> dict[str, Any]:
    """Build a table from the words the browser sends for the selected area.

    The browser already holds the page's words (OCR result or PDF text), so no
    document is uploaded again and nothing is stored on the server.
    """
    body = await request.body()
    if len(body) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data area terlalu besar.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Data area bukan JSON yang valid.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Data area tidak valid.")
    words = payload.get("words")
    if not isinstance(words, list) or len(words) > MAX_WORDS:
        raise HTTPException(status_code=400, detail="Daftar kata tidak valid.")
    columns = payload.get("columns")
    if columns is not None and not isinstance(columns, list):
        raise HTTPException(status_code=400, detail="Garis kolom tidak valid.")
    return build_area_table(
        words,
        _box(payload.get("bbox")),
        columns,
        first_row_header=bool(payload.get("first_row_header")),
    )
