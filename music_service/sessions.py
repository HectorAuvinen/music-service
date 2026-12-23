"""Private recording sessions, independent of the song practice library."""
import json
import subprocess
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, HttpUrl


class SessionInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field(default="", max_length=200)


class SampleInput(BaseModel):
    start: float = Field(ge=0, le=86400)
    duration: float = Field(gt=0, le=3600)


class Sessions:
    def __init__(self, root: Path, source: HttpUrl):
        self.root = root
        self.source = source
        self.lock = RLock()
        self.active = None

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)

    def directory(self, session_id: UUID):
        path = self.root / str(session_id)
        if not (path / "metadata.json").is_file():
            raise HTTPException(404, "Session not found")
        return path

    def start(self, body: SessionInput):
        with self.lock:
            if self.active is not None:
                raise HTTPException(409, "Stop the current session first")
            self.initialize()
            session_id = uuid4()
            path = self.root / str(session_id)
            path.mkdir()
            metadata = {"id": str(session_id), **body.model_dump(), "source": str(self.source)}
            (path / "metadata.json").write_text(json.dumps(metadata))
            with (path / "capture.log").open("wb") as log:
                try:
                    process = subprocess.Popen([
                        "ffmpeg", "-hide_banner", "-loglevel", "error",
                        "-rw_timeout", "10000000", "-i", str(self.source),
                        "-map", "0:a:0", "-map_metadata", "-1",
                        "-c:a", "flac", "-t", "14400", "-n", str(path / "master.flac"),
                    ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)
                except OSError as error:
                    raise HTTPException(503, "Recorder unavailable") from error
            self.active = (session_id, process)
            return metadata

    def stop(self):
        with self.lock:
            if self.active is None:
                raise HTTPException(409, "No active session")
            session_id, process = self.active
            try:
                if process.poll() is None:
                    try:
                        process.communicate(b"q\n", timeout=15)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try:
                            process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.communicate()
                return {"id": str(session_id), "exit_code": process.returncode}
            finally:
                self.active = None

    def close(self):
        with self.lock:
            if self.active is not None:
                self.stop()

    def list(self):
        self.initialize()
        with self.lock:
            return [
                {**json.loads(p.read_text()), "active": bool(
                    self.active and str(self.active[0]) == p.parent.name
                    and self.active[1].poll() is None
                )}
                for p in sorted(self.root.glob("*/metadata.json"))
            ]

    def master(self, session_id: UUID):
        path = self.directory(session_id) / "master.flac"
        if self.active and self.active[0] == session_id:
            raise HTTPException(409, "Stop recording first")
        if not path.is_file() or not path.stat().st_size:
            raise HTTPException(404, "No recorded audio")
        return path

    def sample(self, session_id: UUID, body: SampleInput):
        master = self.master(session_id)
        samples = master.parent / "samples"
        samples.mkdir(exist_ok=True)
        target = samples / f"{uuid4()}.wav"
        try:
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-ss", str(body.start),
                "-i", str(master), "-t", str(body.duration), "-c:a", "pcm_s24le",
                "-abort_on", "empty_output", "-n", str(target),
            ], check=True, timeout=120, capture_output=True)
        except (OSError, subprocess.SubprocessError) as error:
            target.unlink(missing_ok=True)
            raise HTTPException(422, "Sample extraction failed") from error
        return FileResponse(target, media_type="audio/wav", filename=target.name)


def session_router(store: Sessions):
    router = APIRouter(prefix="/api/audio/sessions", tags=["Audio sessions"])
    router.add_api_route("", store.list, methods=["GET"])
    router.add_api_route("", store.start, methods=["POST"], status_code=201)
    router.add_api_route("/stop", store.stop, methods=["POST"])

    @router.get("/{session_id}/audio")
    def download(session_id: UUID):
        return FileResponse(store.master(session_id), media_type="audio/flac", filename="master.flac")

    @router.post("/{session_id}/samples")
    def sample(session_id: UUID, body: SampleInput):
        return store.sample(session_id, body)

    return router
