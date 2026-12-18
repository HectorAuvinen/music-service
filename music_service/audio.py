"""Private audio files; SQLite stores only metadata for uploaded tracks."""
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import uuid4

from .models import Track

MAX_AUDIO_BYTES = 100 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024


class InvalidAudio(ValueError):
    pass


class AudioTooLarge(InvalidAudio):
    pass


class AudioStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def initialize(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)

    def file(self, track: Track) -> Path:
        # Never use the client-provided filename as a filesystem path.
        if Path(track.stored_name).name != track.stored_name:
            raise InvalidAudio("Invalid stored filename")
        return self.path / track.stored_name

    def save(self, song_id: int, filename: str, source: BinaryIO) -> Track:
        filename = Path(filename.replace("\\", "/")).name[:200]
        extension = Path(filename).suffix.lower()
        if extension not in {".mp3", ".wav"}:
            raise InvalidAudio("Upload an MP3 or WAV file.")
        header = source.read(12)
        source.seek(0)
        is_wav = header[:4] == b"RIFF" and header[8:12] == b"WAVE"
        is_mp3 = header[:3] == b"ID3" or (len(header) >= 2 and header[0] == 255 and header[1] & 224 == 224)
        if not (is_wav if extension == ".wav" else is_mp3):
            raise InvalidAudio("File header does not match the audio format.")
        stored_name = f"{uuid4().hex}{extension}"
        size = 0
        pending: Path | None = None
        try:
            with NamedTemporaryFile(dir=self.path, prefix=".upload-", delete=False) as target:
                pending = Path(target.name)
                while chunk := source.read(CHUNK_BYTES):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise AudioTooLarge("Maximum upload size is 100 MiB.")
                    target.write(chunk)
            if not size:
                raise InvalidAudio("Empty audio file.")
            pending.replace(self.path / stored_name)
            return Track(
                song_id=song_id, filename=filename, stored_name=stored_name,
                media_type="audio/wav" if extension == ".wav" else "audio/mpeg",
                size_bytes=size,
            )
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)

    def remove(self, track: Track) -> None:
        self.file(track).unlink(missing_ok=True)
