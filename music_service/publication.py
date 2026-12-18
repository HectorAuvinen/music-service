"""One-way publishing: the public process can read only this sanitized snapshot."""
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Song

TIMESTAMP_LINE = re.compile(r"^\s*\[\d{1,3}:[0-5]\d(?:\.\d{1,3})?\]\s*$")


def static_tab(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not TIMESTAMP_LINE.fullmatch(line)).strip()


def write_snapshot(directory: Path, songs: list[Song]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    records = [
        {"id": song.id, "title": song.title, "artist": song.artist, "bass_tab": static_tab(song.bass_tab)}
        for song in songs
    ]
    pending: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as f:
            pending = Path(f.name)
            json.dump(records, f, ensure_ascii=False)
        pending.replace(directory / "tabs.json")
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def read_snapshot(directory: Path) -> list[Song]:
    try:
        data = json.loads((directory / "tabs.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return [Song.model_validate(item) for item in data]
