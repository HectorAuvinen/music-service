"""Versioned, validated bass tablature and static publication rendering."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Pitch = Annotated[str, StringConstraints(pattern=r"^[A-G][#b]?[0-4]$")]
Step = Annotated[int, Field(strict=True, ge=0)]
Fret = Annotated[int, Field(strict=True, ge=0, le=24)] | Literal["x"]


class TabNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Step
    string: Step
    fret: Fret
    duration: Annotated[int, Field(strict=True, ge=1)] = 1


class TabScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    tuning: list[Pitch] = Field(default_factory=lambda: ["G2", "D2", "A1", "E1"], min_length=4, max_length=6)
    bpm: float = Field(default=120, ge=20, le=300, allow_inf_nan=False)
    beats_per_bar: int = Field(default=4, ge=2, le=12)
    steps_per_beat: Literal[1, 2, 4, 8] = 4
    bars: int = Field(default=4, ge=1, le=256)
    offset_seconds: float = Field(default=0, ge=0, le=600, allow_inf_nan=False)
    notes: list[TabNote] = Field(default_factory=list, max_length=24_576)

    @property
    def steps(self) -> int:
        return self.bars * self.beats_per_bar * self.steps_per_beat

    @model_validator(mode="after")
    def check_grid(self) -> "TabScore":
        if self.steps > 4096:
            raise ValueError("A score can have at most 4096 subdivisions")
        ends: dict[int, int] = {}
        for note in sorted(self.notes, key=lambda n: (n.string, n.step)):
            if note.string >= len(self.tuning) or note.step + note.duration > self.steps:
                raise ValueError("Note outside the score grid")
            if note.step < ends.get(note.string, 0):
                raise ValueError("Overlapping notes on the same string")
            ends[note.string] = note.step + note.duration
        return self


def score_to_ascii(score: TabScore) -> str:
    """Render fixed-width frets and sustains, wrapping every two measures."""
    cells = [["---"] * score.steps for _ in score.tuning]
    for note in score.notes:
        cells[note.string][note.step] = str(note.fret).rjust(2, "-") + "-"
        for step in range(note.step + 1, note.step + note.duration):
            cells[note.string][step] = "~~~"
    measure = score.beats_per_bar * score.steps_per_beat
    blocks = [f"{score.bpm:g} BPM · {score.beats_per_bar}/4"]
    for first in range(0, score.bars, 2):
        lines = []
        for pitch, row in zip(score.tuning, cells, strict=True):
            bars = ["".join(row[b * measure:(b + 1) * measure])
                    for b in range(first, min(first + 2, score.bars))]
            lines.append(f"{pitch:>3}|" + "|".join(bars) + "|")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
