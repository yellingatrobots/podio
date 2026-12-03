"""Master: the NLE's export in, the file to publish out.

    EPISODE.mov ──▶ gain ──▶ bus compressor ──▶ -16 LUFS ──▶ EPISODE_mastered.mp4

The takes arrive at delivery loudness already, but the mix of them does not
stay there: overlapping speakers, bumpers and whatever was moved in the NLE
shift it. This runs once, on the mix, and writes the only lossy audio encode
of the episode. The picture is copied.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg
from .deliver import Leveled, Loudness, level, measure
from .levels import Measured, delivery_gain
from .stages import Compressor

OUTPUT_SUFFIX = "_mastered"
#: Evens out what the per-take compressors cannot see: one speaker against the
#: other, and laughter over speech. Gentle and slow, because each take has
#: already been through its rig's faster 3:1.
BUS_COMPRESSOR = Compressor(
    threshold_db=-18.0, ratio=2.0, attack_ms=20.0, release_ms=250.0
)


@dataclass(frozen=True)
class Mastered:
    source: Loudness
    leveled: Leveled
    delivered: Loudness
    output: Path


def output_path(source: Path) -> Path:
    return source.with_name(f"{source.stem}{OUTPUT_SUFFIX}.mp4")


def bus_chain(source_lufs: float, *, compress: bool) -> str:
    """The gain that puts the mix at delivery loudness, then the compressor.

    The gain comes first so that the compressor's threshold means the same
    thing whatever level the NLE exported at. The working file is float, so
    nothing clips here; the peaks are the limiter's to catch.
    """
    gain = f"volume={delivery_gain(source_lufs):g}dB"
    if not compress:
        return gain
    # A compressor resolves nothing against a noise floor and loads no model.
    return f"{gain},{BUS_COMPRESSOR.filter(Measured(floor_db=0.0), Path())}"


def master(source: Path, output: Path, *, compress: bool) -> Mastered:
    """Write `source` to `output` at delivery loudness, its picture copied."""
    with tempfile.TemporaryDirectory(prefix="podio_") as tmp:
        work = Path(tmp)
        bus = work / "bus.wav"
        exported = measure(source)
        chain = bus_chain(exported.integrated_lufs, compress=compress)
        mixed = Loudness(*ffmpeg.parse_loudness(
            ffmpeg.run(ffmpeg.render_command(source, chain, bus))
        ))
        leveled = level(bus, mixed, work / "mastered.wav")
        with ffmpeg.whole(output) as written:
            ffmpeg.encode_video(source, work / "mastered.wav", written)
    # Encoding moves the true peak; the limiter's half-dB margin should absorb
    # it, and the caller says so when it has not.
    return Mastered(exported, leveled, measure(output), output)
