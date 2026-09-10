from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/mock")

_RESY = Path(__file__).resolve().parent.parent / "mock" / "resy.html"


@router.get("/resy", response_class=HTMLResponse)
def resy() -> HTMLResponse:
    """A self-contained fake reservation site the computer-use agent books against in the demo."""
    return HTMLResponse(_RESY.read_text(encoding="utf-8"))
