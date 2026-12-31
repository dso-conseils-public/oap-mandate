from pathlib import Path
import re

from fastapi import APIRouter
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse

BASE_PATH = Path(__file__).resolve().parent.parent.parent
FRONTEND_PATH = BASE_PATH.parent / "frontend" / "dist" / "frontend" / "browser"
root = APIRouter()


@root.get("/app", include_in_schema=False)
def frontend_redirect():
    return RedirectResponse("/app/", status_code=307)


@root.get("/app/{resource:path}", include_in_schema=False)
def frontend(resource: str):
    build_dir = FRONTEND_PATH.resolve()
    index = (build_dir / "index.html").resolve()
    if not index.is_relative_to(build_dir) or not index.is_file():
        return PlainTextResponse("Angular frontend build not found", status_code=503)

    requested = (build_dir / resource).resolve()
    if not requested.is_relative_to(build_dir):
        return PlainTextResponse("Not found", status_code=404)
    if requested.is_file():
        if re.fullmatch(r"(?:main|chunk|styles)-[A-Z0-9]{8}\.(?:js|css)", resource):
            return FileResponse(
                requested, headers={"Cache-Control": "private, max-age=31536000, immutable"}
            )
        return FileResponse(requested, headers={"Cache-Control": "private, no-cache"})
    if Path(resource).suffix:
        return PlainTextResponse("Not found", status_code=404)
    return FileResponse(index, headers={"Cache-Control": "private, no-cache"})


@root.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/app/", status_code=302)


@root.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(openapi_url="/openapi.json", title="OAP-MANDATE API")
