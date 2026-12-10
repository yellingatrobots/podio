"""Core data types passed between stages."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Char:
    """One character of a word, with its time boundaries if alignment had them."""

    text: str
    start: float | None
    end: float | None


@dataclass(frozen=True)
class Word:
    """A single transcribed word with its time boundaries (seconds)."""

    text: str
    start: float
    end: float
    confidence: float = 1.0
    #: One per character of `text`, in order; empty when they are not known.
    #: What puts a stem's tone on its own letters.
    chars: tuple[Char, ...] = ()

    def __post_init__(self):
        assert not self.chars or len(self.chars) == len(self.text)


@dataclass(frozen=True)
class CensorSpan:
    """A stretch of audio that should be bleeped."""

    start: float
    end: float
    term: str          # the matched list entry (canonical form)
    source_text: str   # what the ASR actually transcribed
    confidence: float
    #: An edge inside a word is where a stem meets the rest of the word. It
    #: is not inset: moving it in would let the end of the stem be heard.
    start_inside_word: bool = False
    end_inside_word: bool = False


@dataclass
class Manifest:
    """The detection pass output: every span to bleep, plus metadata.

    Deliberately audio-agnostic — it is an edit list. A later rendering stage
    consumes it to produce censored audio, and a human can review or override
    it first.
    """

    audio_path: str
    spans: list[CensorSpan] = field(default_factory=list)
    version: int = SCHEMA_VERSION
    generated_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "audio_path": self.audio_path,
            "generated_at": self.generated_at,
            "spans": [dataclasses.asdict(s) for s in self.spans],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)


@dataclass
class Transcript:
    """The full ASR word list for a file — the auditable record behind a
    manifest. Written as a sibling `*_transcript.json` so the manifest stays a
    lean edit-list while every run remains reviewable.
    """

    audio_path: str
    words: list[Word] = field(default_factory=list)
    version: int = SCHEMA_VERSION
    generated_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "audio_path": self.audio_path,
            "generated_at": self.generated_at,
            "text": " ".join(w.text for w in self.words),
            # The characters' times are what a span was cut by, and the
            # span is in the manifest; here they would be most of the file.
            "words": [
                {"text": w.text, "start": w.start, "end": w.end,
                 "confidence": w.confidence}
                for w in self.words
            ],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)
