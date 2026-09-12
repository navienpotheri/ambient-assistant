from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/mock")

_DIR = Path(__file__).resolve().parent.parent / "mock"
_PAGES = {"resy", "food", "movies", "cab"}


@router.get("/{page}", response_class=HTMLResponse)
def mock_page(page: str) -> HTMLResponse:
    """Self-contained fake sites the computer-use agent acts against in the demo/beta."""
    if page not in _PAGES:
        raise HTTPException(404)
    return HTMLResponse((_DIR / f"{page}.html").read_text(encoding="utf-8"))
