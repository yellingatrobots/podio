"""Bring audio to delivery loudness: -16 LUFS integrated, under -1 dBTP.

One constant gain to the target and a true-peak limiter to catch what that
pushes over. Limiting costs loudness, so the gain is corrected by what each
render fell short and the audio rendered again until it settles. Encoding
moves the true peak, so an encoded file is metered again with `measure`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg
from .levels import TARGET_LUFS, delivery_gain, delivery_settled

#: Each pass is a full render; raw speech settles in two or three.
MAX_PASSES = 4


@dataclass(frozen=True)
class Loudness:
    integrated_lufs: float
    true_peak_db: float


@dataclass(frozen=True)
class Leveled:
    #: The gain of the render that was kept: the one `rendered` meters.
    gain_db: float
    rendered: Loudness
    #: False when the passes ran out before the render came to the target.
    settled: bool


def measure(path: Path) -> Loudness:
    return Loudness(*ffmpeg.parse_loudness(ffmpeg.run(ffmpeg.measure_command(path))))


def level(source: Path, measured: Loudness, destination: Path) -> Leveled:
    """Write `source` to `destination` (24-bit wav) at delivery loudness.

    `measured` is what `source` meters at, passed in because the caller has
    just metered it on the way past.
    """
    gain = delivery_gain(measured.integrated_lufs)
    rendered = _render(source, gain, destination)
    passes = 1
    while not delivery_settled(rendered.integrated_lufs) and passes < MAX_PASSES:
        gain += TARGET_LUFS - rendered.integrated_lufs
        rendered = _render(source, gain, destination)
        passes += 1
    assert passes <= MAX_PASSES
    return Leveled(gain, rendered, delivery_settled(rendered.integrated_lufs))


def _render(source: Path, gain_db: float, destination: Path) -> Loudness:
    return Loudness(*ffmpeg.parse_loudness(
        ffmpeg.run(ffmpeg.level_command(source, gain_db, destination))
    ))


def unsettled(leveled: Leveled) -> str:
    """What to say of a render that the passes ran out on."""
    assert not leveled.settled
    return (
        f"leveling did not settle in {MAX_PASSES} passes: "
        f"I {leveled.rendered.integrated_lufs:.1f} LUFS at {leveled.gain_db:+.1f} dB, "
        f"target {TARGET_LUFS:g} LUFS"
    )
