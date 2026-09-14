"""A bookmarkable page for one-tap location sharing, using the phone's native
geolocation permission prompt instead of sending a WhatsApp location pin by hand."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from app.config import settings

router = APIRouter()

_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Share location</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  button {{ font-size: 20px; padding: 18px 32px; border-radius: 999px; border: none;
            background: #4f7cff; color: white; font-weight: 600; }}
  button:active {{ background: #3a63e0; }}
  #status {{ margin-top: 20px; min-height: 24px; color: #aab; }}
</style>
</head>
<body>
<button id="share">Share my location</button>
<div id="status"></div>
<script>
  const token = new URLSearchParams(location.search).get("token") || "";
  const status = document.getElementById("status");
  document.getElementById("share").onclick = () => {{
    status.textContent = "Getting location...";
    navigator.geolocation.getCurrentPosition(async (pos) => {{
      try {{
        const resp = await fetch("/ingest/location", {{
          method: "POST",
          headers: {{"Content-Type": "application/json", "X-Ingest-Token": token}},
          body: JSON.stringify({{
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
            accuracy: pos.coords.accuracy,
            source: "share_page",
          }}),
        }});
        const data = await resp.json();
        status.textContent = data.place ? `Shared - near ${{data.place}}` : "Shared.";
      }} catch (e) {{
        status.textContent = "Failed to share - check your connection.";
      }}
    }}, () => {{
      status.textContent = "Location permission denied.";
    }}, {{ enableHighAccuracy: true, timeout: 10000 }});
  }};
</script>
</body>
</html>"""


@router.get("/share-location", response_class=HTMLResponse)
def share_location_page(token: str = "") -> HTMLResponse:
    if not settings.ingest_token or token != settings.ingest_token:
        raise HTTPException(status_code=403, detail="bad or missing token")
    return HTMLResponse(_PAGE)
