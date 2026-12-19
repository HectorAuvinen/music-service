import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .models import Recording, Song, SongInput, Track
from .score import TabScore, score_to_ascii

SCHEMA = """
BEGIN;

CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    bass_tab TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scores (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    score_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    requested_seconds INTEGER NOT NULL CHECK (requested_seconds > 0),
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    audio BLOB NOT NULL CHECK (length(audio) > 0)
);

CREATE INDEX IF NOT EXISTS recordings_by_song ON recordings(song_id, id);

CREATE TABLE IF NOT EXISTS tracks (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    stored_name TEXT NOT NULL UNIQUE,
    media_type TEXT NOT NULL CHECK (media_type IN ('audio/mpeg', 'audio/wav')),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0)
);

CREATE TABLE IF NOT EXISTS publications (
    id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    bass_tab TEXT NOT NULL
);

COMMIT;
"""


class MissingResource(LookupError):
    """The requested resource does not exist."""


def required_row(cursor: sqlite3.Cursor, resource: str) -> sqlite3.Row:
    with closing(cursor):
        try:
            return next(cursor)
        except StopIteration as error:
            raise MissingResource(f"{resource} not found") from error


class MusicLibrary:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON").close()
            with connection:
                yield connection

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL").close()
            connection.executescript(SCHEMA)

    def songs(self) -> list[Song]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM songs ORDER BY title COLLATE NOCASE, id")
            return [Song.model_validate(dict(row)) for row in rows]

    def song(self, song_id: int) -> Song:
        with self._connect() as connection:
            row = required_row(connection.execute("SELECT * FROM songs WHERE id = ?", (song_id,)), "Song")
            return Song.model_validate(dict(row))

    def add_song(self, song: SongInput) -> Song:
        with self._connect() as connection:
            with closing(connection.execute(
                "INSERT INTO songs (title, artist, bass_tab) VALUES (?, ?, ?) RETURNING *",
                (song.title, song.artist, song.bass_tab),
            )) as cursor:
                return Song.model_validate(dict(next(cursor)))

    def update_song(self, song_id: int, song: SongInput) -> Song:
        with self._connect() as connection:
            current = required_row(connection.execute(
                "SELECT bass_tab FROM songs WHERE id = ?", (song_id,)), "Song")
            if current["bass_tab"] != song.bass_tab:
                connection.execute("DELETE FROM scores WHERE song_id = ?", (song_id,))
            cursor = connection.execute(
                "UPDATE songs SET title = ?, artist = ?, bass_tab = ? WHERE id = ? RETURNING *",
                (song.title, song.artist, song.bass_tab, song_id),
            )
            return Song.model_validate(dict(required_row(cursor, "Song")))

    def score(self, song_id: int) -> TabScore | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT score_json FROM scores WHERE song_id = ?", (song_id,)).fetchone()
            return TabScore.model_validate_json(row["score_json"]) if row else None

    def save_score(self, song_id: int, score: TabScore) -> None:
        with self._connect() as connection:
            required_row(connection.execute(
                "UPDATE songs SET bass_tab = ? WHERE id = ? RETURNING id",
                (score_to_ascii(score), song_id)), "Song")
            connection.execute(
                """INSERT INTO scores (song_id, score_json) VALUES (?, ?)
                ON CONFLICT(song_id) DO UPDATE SET score_json=excluded.score_json""",
                (song_id, score.model_dump_json()),
            )

    def update_metadata(self, song_id: int, title: str, artist: str) -> None:
        with self._connect() as connection:
            required_row(connection.execute(
                "UPDATE songs SET title = ?, artist = ? WHERE id = ? RETURNING id",
                (title, artist, song_id)), "Song")

    def delete_song(self, song_id: int) -> None:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM songs WHERE id = ? RETURNING id", (song_id,))
            required_row(cursor, "Song")

    def recordings(self, song_id: int) -> list[Recording]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, song_id, requested_seconds, recorded_at "
                "FROM recordings WHERE song_id = ? ORDER BY id DESC",
                (song_id,),
            )
            return [Recording.model_validate(dict(row)) for row in rows]

    def add_recording(self, song_id: int, seconds: int, audio: bytes) -> Recording:
        with self._connect() as connection:
            # The song can be deleted while FFmpeg runs. Check it in the insert.
            cursor = connection.execute(
                "INSERT INTO recordings (song_id, requested_seconds, audio) "
                "SELECT id, ?, ? FROM songs WHERE id = ? "
                "RETURNING id, song_id, requested_seconds, recorded_at",
                (seconds, audio, song_id),
            )
            return Recording.model_validate(dict(required_row(cursor, "Song")))

    def recording_audio(self, recording_id: int) -> bytes:
        with self._connect() as connection:
            cursor = connection.execute("SELECT audio FROM recordings WHERE id = ?", (recording_id,))
            return required_row(cursor, "Recording")["audio"]

    def delete_recording(self, recording_id: int) -> None:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM recordings WHERE id = ? RETURNING id", (recording_id,))
            required_row(cursor, "Recording")

    def track(self, song_id: int) -> Track | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM tracks WHERE song_id = ?", (song_id,)).fetchone()
            return Track.model_validate(dict(row)) if row else None

    def replace_track(self, track: Track) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO tracks (song_id, filename, stored_name, media_type, size_bytes)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(song_id) DO UPDATE SET filename=excluded.filename,
                    stored_name=excluded.stored_name, media_type=excluded.media_type,
                    size_bytes=excluded.size_bytes""",
                (track.song_id, track.filename, track.stored_name, track.media_type, track.size_bytes),
            )

    def delete_track(self, song_id: int) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM tracks WHERE song_id = ?", (song_id,))

    def publications(self) -> list[Song]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM publications ORDER BY title COLLATE NOCASE, id")
            return [Song.model_validate(dict(row)) for row in rows]

    def publication(self, song_id: int) -> Song | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM publications WHERE id = ?", (song_id,)).fetchone()
            return Song.model_validate(dict(row)) if row else None

    def publish(self, song: Song) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO publications (id, title, artist, bass_tab) VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                    artist=excluded.artist, bass_tab=excluded.bass_tab""",
                (song.id, song.title, song.artist, song.bass_tab),
            )

    def unpublish(self, song_id: int) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM publications WHERE id = ?", (song_id,))
