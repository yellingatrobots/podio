"""Censor a cleaned take: detect the spans, then splice the tone over them.

Detection listens to the cleaned take rather than the raw one — denoising and
gating measurably help the ASR — and the tone goes on last, after leveling,
so it never passes through the compressor or the gate.
"""

from __future__ import annotations

from pathlib import Path

from .bleep import render_file
from .detect import transcribe_and_detect
from .transcribe import Transcriber
from .wordlist import WordList

OUTPUT_SUFFIX = "_censored"


def output_path(source: Path, *, has_picture: bool) -> Path:
    """Where `podio censor` writes `source`, bleeped and otherwise as it was.

    A picture goes into a .mov, the container that keeps the audio PCM; audio
    alone is written as a .wav, whatever it came in.
    """
    suffix = ".mov" if has_picture else ".wav"
    return source.with_name(f"{source.stem}{OUTPUT_SUFFIX}{suffix}")


def manifest_path(directory: Path, take_name: str) -> Path:
    return Path(directory) / f"{take_name}_manifest.json"


def transcript_path(directory: Path, take_name: str) -> Path:
    return Path(directory) / f"{take_name}_transcript.json"


def censored_path(directory: Path, take_name: str) -> Path:
    return Path(directory) / f"{take_name}_censored.wav"


def detect_into(
    cleaned: Path,
    directory: Path,
    take_name: str,
    wordlist: WordList,
    transcriber: Transcriber,
    *,
    inset: float,
    min_confidence: float,
) -> tuple[Path, int]:
    """Transcribe `cleaned`, write the manifest and transcript into
    `directory`, return (manifest path, spans)."""
    # Handed the cleaned take as it is: a transcriber owns the decode its model
    # needs, and WhisperX already shells out to ffmpeg for mono 16 kHz. Doing it
    # here as well only wrote a temp copy for WhisperX to convert a second time.
    transcript, manifest = transcribe_and_detect(
        str(cleaned), transcriber, wordlist,
        inset=inset, min_confidence=min_confidence,
    )

    written = manifest_path(directory, take_name)
    _ = written.write_text(manifest.to_json())
    _ = transcript_path(directory, take_name).write_text(transcript.to_json())
    return written, len(manifest.spans)


def splice(cleaned: Path, manifest: Path, directory: Path, take_name: str) -> Path:
    """Render the censored take from a manifest and the cleaned take."""
    return render_file(cleaned, manifest, censored_path(directory, take_name))
