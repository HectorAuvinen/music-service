"""Public read-only HTML. No database or audio access, no private routes."""
from os import environ
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from .publication import read_snapshot


def create_public_app(directory: Path) -> FastAPI:
    templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
    app = FastAPI(title="Published bass tabs", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz", include_in_schema=False)
    def health() -> Response:
        return Response(status_code=200 if (directory / "tabs.json").exists() else 503)

    @app.get("/music", include_in_schema=False)
    def redirect() -> Response:
        return RedirectResponse("/music/", status_code=308)

    @app.get("/music/", response_class=HTMLResponse)
    def index(request: Request) -> Response:
        return templates.TemplateResponse(request, "public_index.html", {"songs": read_snapshot(directory)},
                                          headers={"Cache-Control": "no-store"})

    @app.get("/music/{song_id:int}/", response_class=HTMLResponse)
    def detail(request: Request, song_id: int) -> Response:
        song = next((s for s in read_snapshot(directory) if s.id == song_id), None)
        if song is None:
            raise HTTPException(404, "Tab not found")
        return templates.TemplateResponse(request, "public_tab.html", {"song": song},
                                          headers={"Cache-Control": "no-store"})

    return app


app = create_public_app(Path(environ.get("MUSIC_PUBLIC_DIR", "data/published")))
