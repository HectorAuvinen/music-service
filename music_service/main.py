from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from os import environ
from pathlib import Path
from threading import RLock
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pydantic import HttpUrl, ValidationError

from .score import TabScore
from .sessions import SessionInput, Sessions, session_router
from .automatic import AutomaticRecorder

from .audio import AudioStore, AudioTooLarge, InvalidAudio
from .publication import static_tab, write_snapshot
from .security import PrivateAccess
from .library import MissingResource, MusicLibrary
from .models import (
    ARTIST_LIMIT,
    DEFAULT_CLIP_SECONDS,
    MAX_CLIP_SECONDS,
    TAB_LIMIT,
    TITLE_LIMIT,
    Title,
    Artist,
    CaptureInput,
    Recording,
    PublishInput,
    Track,
    Song,
    SongInput,
)
from .recorder import CaptureFailed, CaptureTimedOut, RecorderUnavailable, capture_icecast

ResourceId = Annotated[int, PathParam(ge=1, le=2**63 - 1)]
CAPTURE_STATUS = {CaptureFailed: 502, RecorderUnavailable: 503, CaptureTimedOut: 504}


def create_app(
    database_path: Path,
    capture: Callable[[int], bytes],
    *,
    audio_dir: Path | None = None,
    public_dir: Path | None = None,
    admin_user: str = "admin",
    admin_password: str | None = None,
) -> FastAPI:
    library = MusicLibrary(database_path)
    audio = AudioStore(audio_dir or database_path.parent / "audio")
    published = public_dir or database_path.parent / "published"
    lock = RLock()
    sessions = Sessions(database_path.parent / "sessions", HttpUrl(environ.get("MUSIC_CAPTURE_URL") or environ.get("MUSIC_ICECAST_URL", "http://bean:8000/live.mp3")))

    automatic = AutomaticRecorder(
        sessions,
        threshold=float(environ.get("RECORDING_START_THRESHOLD_DB", "-45")),
        start_seconds=float(environ.get("RECORDING_START_DELAY_SECONDS", "2")),
        stop_seconds=float(environ.get("RECORDING_STOP_DELAY_SECONDS", "20")),
    ) if environ.get("AUTOMATIC_RECORDING", "false").lower() == "true" else None

    def refresh_publications() -> None:
        write_snapshot(published, library.publications())
    templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
    templates.env.globals.update(
        artist_limit=ARTIST_LIMIT,
        title_limit=TITLE_LIMIT,
        tab_limit=TAB_LIMIT,
        max_clip_seconds=MAX_CLIP_SECONDS,
        default_clip_seconds=DEFAULT_CLIP_SECONDS,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        library.initialize()
        audio.initialize()
        refresh_publications()
        sessions.initialize()
        if automatic:
            automatic.start()
        try:
            yield
        finally:
            if automatic:
                automatic.close()
            sessions.close()

    app = FastAPI(title="Music Service", lifespan=lifespan)
    app.include_router(session_router(sessions))
    app.add_middleware(PrivateAccess, username=admin_user, password=admin_password)
    app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")

    @app.get("/healthz", include_in_schema=False)
    def health() -> Response:
        healthy = admin_password != "" and (automatic is None or automatic.thread.is_alive())
        return Response(status_code=200 if healthy else 503)

    @app.exception_handler(InvalidAudio)
    async def invalid_audio(_: Request, error: InvalidAudio) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=413 if isinstance(error, AudioTooLarge) else 422)

    @app.exception_handler(MissingResource)
    async def missing_resource(_: Request, error: MissingResource) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(CaptureFailed)
    async def capture_error(_: Request, error: CaptureFailed) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=CAPTURE_STATUS.get(type(error), 502))

    @app.get("/api/songs", tags=["Library"])
    def list_songs() -> list[Song]:
        return library.songs()

    @app.post("/api/songs", status_code=201, tags=["Library"])
    def create_song(body: SongInput) -> Song:
        return library.add_song(body)

    @app.get("/api/songs/{song_id}", tags=["Library"])
    def get_song(song_id: ResourceId) -> Song:
        return library.song(song_id)

    @app.put("/api/songs/{song_id}", tags=["Library"])
    def replace_song(song_id: ResourceId, body: SongInput) -> Song:
        with lock:
            return library.update_song(song_id, body)

    @app.delete("/api/songs/{song_id}", status_code=204, tags=["Library"])
    def delete_song(song_id: ResourceId) -> None:
        with lock:
            track = library.track(song_id)
            library.delete_song(song_id)
            if track:
                audio.remove(track)
            refresh_publications()

    @app.get("/api/songs/{song_id}/track", tags=["Tracks"])
    def get_track(song_id: ResourceId) -> Track:
        library.song(song_id)
        track = library.track(song_id)
        if track is None:
            raise MissingResource("Track")
        return track

    @app.put("/api/songs/{song_id}/track", tags=["Tracks"])
    def upload_track(song_id: ResourceId, file: Annotated[UploadFile, File()]) -> Track:
        with lock:
            library.song(song_id)
            previous = library.track(song_id)
            try:
                new = audio.save(song_id, file.filename or "", file.file)
            finally:
                file.file.close()
            try:
                library.replace_track(new)
            except Exception:
                audio.remove(new)
                raise
            if previous:
                audio.remove(previous)
            return new

    @app.get("/api/songs/{song_id}/track/audio", tags=["Tracks"], response_class=FileResponse)
    def track_audio(song_id: ResourceId) -> FileResponse:
        track = get_track(song_id)
        path = audio.file(track)
        if not path.is_file():
            raise MissingResource("Track file")
        return FileResponse(path, media_type=track.media_type)

    @app.delete("/api/songs/{song_id}/track", tags=["Tracks"], status_code=204)
    def delete_track(song_id: ResourceId) -> None:
        with lock:
            track = get_track(song_id)
            library.delete_track(song_id)
            audio.remove(track)

    @app.get("/api/songs/{song_id}/publication", tags=["Publishing"])
    def get_publication(song_id: ResourceId) -> Song | None:
        library.song(song_id)
        return library.publication(song_id)

    @app.put("/api/songs/{song_id}/publication", tags=["Publishing"])
    def publish(song_id: ResourceId, body: PublishInput) -> Song:
        with lock:
            song = library.song(song_id)
            if not static_tab(song.bass_tab):
                raise HTTPException(422, "Add a tab before publishing.")
            library.publish(song)
            refresh_publications()
            return song

    @app.delete("/api/songs/{song_id}/publication", tags=["Publishing"], status_code=204)
    def unpublish(song_id: ResourceId) -> None:
        with lock:
            library.song(song_id)
            library.unpublish(song_id)
            refresh_publications()

    @app.get("/api/songs/{song_id}/recordings", tags=["Recordings"])
    def list_recordings(song_id: ResourceId) -> list[Recording]:
        library.song(song_id)
        return library.recordings(song_id)

    @app.post("/api/songs/{song_id}/recordings", status_code=201, tags=["Recordings"])
    def record_clip(song_id: ResourceId, body: CaptureInput) -> Recording:
        library.song(song_id)
        audio = capture(body.seconds)
        return library.add_recording(song_id, body.seconds, audio)

    @app.get(
        "/api/recordings/{recording_id}/audio",
        response_class=Response,
        responses={200: {"content": {"audio/mpeg": {}}}},
        tags=["Recordings"],
    )
    def recording_audio(recording_id: ResourceId) -> Response:
        return Response(library.recording_audio(recording_id), media_type="audio/mpeg")

    @app.delete("/api/recordings/{recording_id}", status_code=204, tags=["Recordings"])
    def delete_recording(recording_id: ResourceId) -> None:
        library.delete_recording(recording_id)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home(request: Request) -> Response:
        return templates.TemplateResponse(request, "home.html", {"songs": library.songs()})

    @app.get("/recordings", response_class=HTMLResponse, include_in_schema=False)
    def recording_sessions(request: Request) -> Response:
        return templates.TemplateResponse(request, "sessions.html", {"sessions": sessions.list()})

    @app.post("/recordings/{session_id}/metadata", include_in_schema=False)
    def edit_session_metadata(session_id: UUID, body: Annotated[SessionInput, Form()]) -> RedirectResponse:
        sessions.update(session_id, body)
        return RedirectResponse(app.url_path_for("recording_sessions"), status_code=303)

    @app.get("/songs/{song_id}", response_class=HTMLResponse, include_in_schema=False)
    def practice(request: Request, song_id: ResourceId) -> Response:
        song = library.song(song_id)
        score = library.score(song_id)
        return templates.TemplateResponse(
            request, "practice.html", {
                "song": song, "recordings": library.recordings(song_id),
                "score": score.model_dump(mode="json") if score else None,
                "track": library.track(song_id), "publication": library.publication(song_id),
            }
        )

    def to_practice(song_id: int) -> RedirectResponse:
        return RedirectResponse(app.url_path_for("practice", song_id=song_id), status_code=303)

    @app.post("/songs", include_in_schema=False)
    def add_from_page(body: Annotated[SongInput, Form()]) -> RedirectResponse:
        return to_practice(library.add_song(body).id)

    @app.post("/songs/{song_id}", include_in_schema=False)
    def edit_from_page(song_id: ResourceId, body: Annotated[SongInput, Form()]) -> RedirectResponse:
        replace_song(song_id, body)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/metadata", include_in_schema=False)
    def edit_metadata(song_id: ResourceId, title: Annotated[Title, Form()],
                      artist: Annotated[Artist, Form()] = "") -> RedirectResponse:
        with lock:
            library.update_metadata(song_id, title, artist)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/score", include_in_schema=False)
    def save_score_from_page(song_id: ResourceId, score_json: Annotated[str, Form(max_length=2_000_000)]) -> RedirectResponse:
        try:
            score = TabScore.model_validate_json(score_json)
        except ValidationError as error:
            raise HTTPException(422, "Invalid tablature: " + error.errors()[0]["msg"]) from error
        with lock:
            library.save_score(song_id, score)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/record", include_in_schema=False)
    def record_from_page(song_id: ResourceId, body: Annotated[CaptureInput, Form()]) -> RedirectResponse:
        record_clip(song_id, body)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/track", include_in_schema=False)
    def upload_from_page(song_id: ResourceId, file: Annotated[UploadFile, File()]) -> RedirectResponse:
        upload_track(song_id, file)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/track/delete", include_in_schema=False)
    def delete_track_from_page(song_id: ResourceId) -> RedirectResponse:
        delete_track(song_id)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/publish", include_in_schema=False)
    def publish_from_page(song_id: ResourceId, rights_confirmed: Annotated[bool, Form()]) -> RedirectResponse:
        if not rights_confirmed:
            raise HTTPException(422, "Confirm that you can publish the tab.")
        publish(song_id, PublishInput(rights_confirmed=True))
        return to_practice(song_id)

    @app.post("/songs/{song_id}/unpublish", include_in_schema=False)
    def unpublish_from_page(song_id: ResourceId) -> RedirectResponse:
        unpublish(song_id)
        return to_practice(song_id)

    @app.post("/songs/{song_id}/delete", include_in_schema=False)
    def delete_from_page(song_id: ResourceId) -> RedirectResponse:
        delete_song(song_id)
        return RedirectResponse("/", status_code=303)

    @app.post("/songs/{song_id}/recordings/{recording_id}/delete", include_in_schema=False)
    def delete_clip_from_page(song_id: ResourceId, recording_id: ResourceId) -> RedirectResponse:
        if not any(r.id == recording_id for r in library.recordings(song_id)):
            raise MissingResource("Recording")
        delete_recording(recording_id)
        return to_practice(song_id)

    return app


app = create_app(
    Path(environ.get("MUSIC_DATABASE_PATH", "data/music.sqlite3")),
    partial(capture_icecast, HttpUrl(environ.get("MUSIC_ICECAST_URL", "http://bean:8000/live.mp3"))),
    audio_dir=Path(environ.get("MUSIC_AUDIO_DIR", "data/audio")),
    public_dir=Path(environ.get("MUSIC_PUBLIC_DIR", "data/published")),
    admin_user=environ.get("MUSIC_ADMIN_USER", "admin"),
    admin_password=environ.get("MUSIC_ADMIN_PASSWORD", ""),
)
