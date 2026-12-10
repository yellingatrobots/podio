"""Splice the tone over every span in a manifest.

The sample-level work is a pure function over interleaved PCM (unit-tested).
Decoding and muxing belong to `ffmpeg`; this module deals in samples.
"""

from __future__ import annotations

import json
import math
import sys
from array import array
from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing
from pathlib import Path

from . import ffmpeg
from .levels import TONE_LEVEL_DB, tone_amplitude

INT32_MIN, INT32_MAX = -2_147_483_648, 2_147_483_647
#: The tone's peak sample value, fixed at TONE_LEVEL_DB.
TONE_AMPLITUDE = tone_amplitude(TONE_LEVEL_DB, INT32_MAX)
TONE_HZ = 1000.0
#: How long the take and the tone cross over at each edge of a span. A hard
#: cut from speech to tone is a step in the waveform, and a step is a click.
FADE_SECONDS = 0.005

# ffmpeg is told the splice is s32le; `array("i")` has to be exactly that.
assert array("i").itemsize == ffmpeg.SAMPLE_BYTES, "array('i') is not 32-bit here"
assert sys.byteorder == "little", "podio splices little-endian samples only"


def _frame_bounds(
    spans: Iterable[tuple[float, float]], sample_rate: int
) -> list[tuple[int, int]]:
    """Each (start, end) in seconds as a half-open range of frames."""
    return [
        (max(0, round(start * sample_rate)), round(end * sample_rate))
        for start, end in spans
    ]


def _splice(
    samples: array,
    first_frame: int,
    bounds: Sequence[tuple[int, int]],
    *,
    sample_rate: int,
    channels: int,
    freq: float,
    amplitude: int,
    fade_frames: int,
) -> None:
    """Put the tone over the part of each span that falls inside `samples`.

    `samples` is interleaved and starts at `first_frame` of the take, so a
    take cut into chunks comes out the same as the take whole: phase and fade
    are both counted from the span's own first frame.
    """
    assert len(samples) % channels == 0
    frame_count = len(samples) // channels
    for span_first, span_end in bounds:
        fade = min(fade_frames, (span_end - span_first) // 2)
        first = max(span_first, first_frame)
        end = min(span_end, first_frame + frame_count)
        for frame in range(first, end):
            seconds = (frame - span_first) / sample_rate
            tone = int(amplitude * math.sin(2 * math.pi * freq * seconds))
            tone = max(INT32_MIN, min(INT32_MAX, tone))
            # 0 on the span's first and last frame, 1 once the fade is over.
            weight = 1.0
            if fade:
                weight = min(
                    1.0, (frame - span_first) / fade, (span_end - 1 - frame) / fade
                )
            at = (frame - first_frame) * channels
            for index in range(at, at + channels):
                if weight < 1.0:
                    samples[index] = round(samples[index] * (1.0 - weight) + tone * weight)
                else:
                    samples[index] = tone


def bleep_pcm(
    samples: Sequence[int],
    sample_rate: int,
    spans: Iterable[tuple[float, float]],
    *,
    freq: float = TONE_HZ,
    amplitude: int = TONE_AMPLITUDE,
    channels: int = 1,
    fade_seconds: float = FADE_SECONDS,
) -> array:
    """Return a copy of `samples` with a sine tone over each (start, end) span.

    Samples outside every span are left exactly as they were. The tone's phase
    restarts at each span's onset, and it crosses over with the take for
    `fade_seconds` at each edge. `samples` is interleaved, `channels` to a
    frame, and every channel of a frame gets the same tone.
    """
    assert channels >= 1
    assert fade_seconds >= 0
    out = array("i", samples)
    _splice(
        out, 0, _frame_bounds(spans, sample_rate),
        sample_rate=sample_rate, channels=channels, freq=freq,
        amplitude=amplitude, fade_frames=round(fade_seconds * sample_rate),
    )
    return out


def bleep_chunks(
    chunks: Iterable[bytes],
    sample_rate: int,
    spans: Iterable[tuple[float, float]],
    *,
    channels: int,
    freq: float = TONE_HZ,
    amplitude: int = TONE_AMPLITUDE,
    fade_seconds: float = FADE_SECONDS,
) -> Iterator[bytes]:
    """`bleep_pcm` over a take that arrives as raw 32-bit chunks.

    A chunk no span touches is passed on as the bytes it came as.
    """
    assert channels >= 1
    assert fade_seconds >= 0
    frame_bytes = channels * ffmpeg.SAMPLE_BYTES
    bounds = _frame_bounds(spans, sample_rate)
    fade_frames = round(fade_seconds * sample_rate)
    first_frame = 0
    for chunk in chunks:
        assert len(chunk) % frame_bytes == 0, "a chunk must be whole frames"
        end_frame = first_frame + len(chunk) // frame_bytes
        if any(first < end_frame and end > first_frame for first, end in bounds):
            samples = array("i")
            samples.frombytes(chunk)
            _splice(
                samples, first_frame, bounds,
                sample_rate=sample_rate, channels=channels, freq=freq,
                amplitude=amplitude, fade_frames=fade_frames,
            )
            yield samples.tobytes()
        else:
            yield chunk
        first_frame = end_frame


def render_file(
    audio_src, manifest_path, out_path, *, freq: float = TONE_HZ
) -> Path:
    """Bleep `audio_src` per the spans in `manifest_path`, write it to `out_path`.

    The source is decoded to 32-bit PCM at its own rate and channel count
    (full quality, not the 16 kHz mono the ASR hears) and bleeped. A ``.wav``
    `out_path` is written as 24-bit; any other extension (e.g. ``.mov``,
    ``.mp4``) is produced by muxing the bleeped audio back over the source —
    the video stream is copied through untouched and only the audio is
    replaced.

    The take goes from one ffmpeg to the other a chunk at a time, so neither
    a full-length intermediate nor the take itself is ever held: ffmpeg does
    the 24-bit packing, and Python only touches the chunks a span falls in.
    """
    spans = _load_spans(manifest_path)
    out_path = Path(out_path)
    sample_rate, channels = ffmpeg.audio_shape(audio_src)
    if out_path.suffix.lower() == ".wav":
        command = ffmpeg.write_pcm_command(sample_rate, out_path, channels=channels)
    else:
        command = ffmpeg.mux_pcm_command(
            Path(audio_src), sample_rate, out_path, channels=channels
        )
    with closing(
        ffmpeg.decode_chunks(audio_src, frame_bytes=channels * ffmpeg.SAMPLE_BYTES)
    ) as chunks:
        ffmpeg.feed(
            command,
            bleep_chunks(chunks, sample_rate, spans, channels=channels, freq=freq),
        )
    return out_path


def _load_spans(manifest_path) -> list[tuple[float, float]]:
    """The (start, end) of every span in a manifest, which a person may have
    edited. Raises ValueError, naming the file, for what is not a manifest."""
    path = Path(manifest_path)
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: not JSON: {error}") from None
    spans = data.get("spans") if isinstance(data, dict) else None
    if not isinstance(spans, list):
        raise ValueError(f"{path}: a manifest has a list of spans under \"spans\"")
    bounds = []
    for number, span in enumerate(spans, start=1):
        try:
            start, end = float(span["start"]), float(span["end"])
        except (KeyError, TypeError, ValueError):
            start = end = math.nan
        if not (math.isfinite(start) and math.isfinite(end)):
            raise ValueError(
                f"{path}: span {number} needs a start and an end, in seconds"
            )
        # Such a span covers no sample: left in, it would bleep nothing and
        # say nothing, and a hand edit that swapped the two would go unseen.
        if end <= start:
            raise ValueError(
                f"{path}: span {number} ends at or before its start "
                f"({start:g} to {end:g})"
            )
        bounds.append((start, end))
    return bounds
