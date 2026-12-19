from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

TITLE_LIMIT = 200
ARTIST_LIMIT = 200
TAB_LIMIT = 120_000
MAX_CLIP_SECONDS = 30
DEFAULT_CLIP_SECONDS = 10

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_LIMIT)]
Artist = Annotated[str, StringConstraints(strip_whitespace=True, max_length=ARTIST_LIMIT)]
BassTab = Annotated[str, StringConstraints(max_length=TAB_LIMIT)]


class SongInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    artist: Artist = ""
    bass_tab: BassTab = ""


class Song(SongInput):
    id: int


class CaptureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: int = Field(default=DEFAULT_CLIP_SECONDS, ge=1, le=MAX_CLIP_SECONDS)


class Recording(BaseModel):
    id: int
    song_id: int
    requested_seconds: int
    recorded_at: datetime


class Track(BaseModel):
    song_id: int
    filename: str
    stored_name: str
    media_type: Literal["audio/mpeg", "audio/wav"]
    size_bytes: int


class PublishInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rights_confirmed: Literal[True]
