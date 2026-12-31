"""Private recording sessions, independent of the song practice library."""
import json
import os
import select
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, HttpUrl


class SessionInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field(default="", max_length=200)
    album: str = Field(default="", max_length=200)
    side: str = Field(default="", max_length=32)


class SampleInput(BaseModel):
    start: float = Field(ge=0, le=86400)
    duration: float = Field(gt=0, le=3600)


class Sessions:
    def __init__(self, root: Path, source: HttpUrl):
        self.root = root
        self.source = source
        self.lock = RLock()
        self.active = None
        self.pcm_input = False

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)

    def directory(self, session_id: UUID):
        path = self.root / str(session_id)
        if not (path / "metadata.json").is_file():
            raise HTTPException(404, "Session not found")
        return path

    def start(self, body: SessionInput):
        return self._start(body)

    def start_pcm(self, body: SessionInput, rate: int):
        """Encode the automatic monitor's decoded stereo PCM, without another source connection."""
        return self._start(body, pcm_rate=rate)

    def _start(self, body: SessionInput, pcm_rate: int | None = None):
        with self.lock:
            if self.active is not None:
                raise HTTPException(409, "Stop the current session first")
            self.initialize()
            session_id = uuid4()
            path = self.root / str(session_id)
            path.mkdir()
            metadata = {"id": str(session_id), **body.model_dump(), "source": str(self.source),
                        "created_at": datetime.now(timezone.utc).isoformat()}
            (path / "metadata.json").write_text(json.dumps(metadata))
            with (path / "capture.log").open("wb") as log:
                try:
                    source_args = (
                        ["-f", "s32le", "-ar", str(pcm_rate), "-ac", "2", "-i", "pipe:0"]
                        if pcm_rate is not None else
                        ["-rw_timeout", "10000000", "-i", str(self.source)]
                    )
                    process = subprocess.Popen([
                        "ffmpeg", "-hide_banner", "-loglevel", "error", *source_args,
                        "-map", "0:a:0", "-map_metadata", "-1",
                        "-c:a", "flac", "-t", "14400", "-n", str(path / "master.flac"),
                    ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log, bufsize=0)
                    if pcm_rate is not None:
                        os.set_blocking(process.stdin.fileno(), False)
                except OSError as error:
                    raise HTTPException(503, "Recorder unavailable") from error
            self.active = (session_id, process)
            self.pcm_input = pcm_rate is not None
            return metadata

    def write_pcm(self, pcm: bytes, timeout: float = 5):
        """Bound writes so a stalled encoder cannot block signal monitoring."""
        with self.lock:
            if self.active is None or not self.pcm_input:
                raise RuntimeError("No active PCM recording")
            process = self.active[1]
            fd = process.stdin.fileno()
            deadline = monotonic() + timeout
            data = memoryview(pcm)
            while data:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("Recording encoder stopped accepting PCM")
                _, writable, _ = select.select([], [fd], [], min(remaining, 0.25))
                if process.poll() is not None:
                    raise BrokenPipeError("Recording encoder exited")
                if not writable:
                    continue
                try:
                    written = os.write(fd, data)
                except BlockingIOError:
                    continue
                data = data[written:]

    def stop(self):
        with self.lock:
            if self.active is None:
                raise HTTPException(409, "No active session")
            session_id, process = self.active
            try:
                if self.pcm_input:
                    # EOF flushes and finalizes the FLAC encoder.
                    process.stdin.close()
                if process.poll() is None:
                    try:
                        if self.pcm_input:
                            process.wait(timeout=15)
                        else:
                            process.communicate(b"q\n", timeout=15)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                return {"id": str(session_id), "exit_code": process.returncode}
            finally:
                self.active = None
                self.pcm_input = False

    def close(self):
        with self.lock:
            if self.active is not None:
                self.stop()

    def _metadata(self, path: Path):
        metadata_path = path / "metadata.json"
        metadata = json.loads(metadata_path.read_text())
        metadata.setdefault("album", "")
        metadata.setdefault("side", "")
        metadata.setdefault("created_at", datetime.fromtimestamp(
            metadata_path.stat().st_mtime, timezone.utc
        ).isoformat())
        return metadata

    def _describe(self, path: Path):
        audio = path / "master.flac"
        return {
            **self._metadata(path),
            "active": bool(self.active and str(self.active[0]) == path.name
                           and self.active[1].poll() is None),
            "has_audio": audio.is_file() and audio.stat().st_size > 0,
        }

    def get(self, session_id: UUID):
        with self.lock:
            return self._describe(self.directory(session_id))

    def update(self, session_id: UUID, body: SessionInput):
        with self.lock:
            directory = self.directory(session_id)
            metadata = self._metadata(directory)
            metadata.update(body.model_dump())
            target = directory / "metadata.json"
            temporary = directory / "metadata.tmp"
            temporary.write_text(json.dumps(metadata, ensure_ascii=False))
            temporary.replace(target)
            return self._describe(directory)

    def list(self):
        self.initialize()
        with self.lock:
            sessions = [self._describe(p.parent) for p in self.root.glob("*/metadata.json")]
            return sorted(sessions, key=lambda session: session["created_at"], reverse=True)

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

    router.add_api_route("/{session_id}", store.get, methods=["GET"])
    router.add_api_route("/{session_id}", store.update, methods=["PUT"])

    @router.get("/{session_id}/audio")
    def download(session_id: UUID):
        return FileResponse(store.master(session_id), media_type="audio/flac", filename="master.flac")

    @router.post("/{session_id}/samples")
    def sample(session_id: UUID, body: SampleInput):
        return store.sample(session_id, body)

    return router
