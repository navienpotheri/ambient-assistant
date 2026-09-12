"""Google Slides - create a presentation with one title+body slide per entry given."""

from __future__ import annotations

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def _service(creds: Credentials):
    return build("slides", "v1", credentials=creds, cache_discovery=False)


def create_presentation(creds: Credentials, title: str, slides: list[str]) -> str:
    """Create a presentation titled `title`; each entry in `slides` becomes a TITLE_AND_BODY
    slide (first line as the title, the rest as body text). Returns the presentation URL."""
    svc = _service(creds)
    pres = svc.presentations().create(body={"title": title}).execute()
    pres_id = pres["presentationId"]

    requests = []
    for i, slide_text in enumerate(slides):
        slide_id = f"slide_{i}"
        title_line, _, body_text = slide_text.partition("\n")
        requests.append(
            {
                "createSlide": {
                    "objectId": slide_id,
                    "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
                }
            }
        )
        requests.append({"_slide_id": slide_id, "_title": title_line, "_body": body_text})

    if requests:
        # Placeholder ids aren't known until the slide is created, so create slides first,
        # then look up their placeholders in a second call before inserting text.
        create_only = [r for r in requests if "createSlide" in r]
        svc.presentations().batchUpdate(
            presentationId=pres_id, body={"requests": create_only}
        ).execute()

        pres = svc.presentations().get(presentationId=pres_id).execute()
        text_requests = []
        meta = [r for r in requests if "createSlide" not in r]
        for page, m in zip(pres["slides"][-len(meta):], meta):
            for el in page.get("pageElements", []):
                ph = el.get("shape", {}).get("placeholder", {})
                if ph.get("type") == "TITLE" and m["_title"]:
                    text_requests.append(
                        {"insertText": {"objectId": el["objectId"], "text": m["_title"]}}
                    )
                elif ph.get("type") == "BODY" and m["_body"]:
                    text_requests.append(
                        {"insertText": {"objectId": el["objectId"], "text": m["_body"]}}
                    )
        if text_requests:
            svc.presentations().batchUpdate(
                presentationId=pres_id, body={"requests": text_requests}
            ).execute()

    return f"https://docs.google.com/presentation/d/{pres_id}/edit"
