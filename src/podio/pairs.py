"""A pair to compare by ear: one excerpt of a take through two chains.

The two are brought to one loudness, by one constant gain each. Of two
versions of a voice the louder one sounds better, whatever else was done to
it, so a pair that is not matched is judged by its level. No limiter is in
the way: a limiter would be a third thing that differs between the two.
"""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg
from .config import Spec
from .levels import TARGET_LUFS, TRUE_PEAK_LIMIT_DB, Measured
from .stages import build_chain

#: This much of the take before the excerpt is run through the chain with
#: it, and cut off: the release of the gate is a quarter of a second, and a
#: denoiser and a compressor come to rest in less.
LEAD_SECONDS = 2.0
#: What ebur128 gives for audio with no block loud enough to count: there
#: is then no loudness to match at.
NO_LOUDNESS_LUFS = -70.0
FIRST, SECOND = "first.wav", "second.wav"


@dataclass(frozen=True)
class Pair:
    """The two files of a pair, in the order they are heard."""

    first: Path
    second: Path
    #: How far apart in loudness the two still are, in LU.
    difference_lu: float


def render(
    source: Path,
    chains: tuple[list[Spec], list[Spec]],
    measured: Measured,
    models_dir: Path,
    excerpt: tuple[float, float],
    directory: Path,
) -> Pair:
    """Write `excerpt` of `source` through each of `chains` to `directory`,
    as first.wav and second.wav: 24-bit, at the working rate.

    Each chain is resolved against `measured`, the floor of the whole take,
    so that a threshold is where it is when the take is prepped. The two
    are brought to the delivery loudness, as they are heard in the episode,
    or as near to it as both can be with no peak over the true-peak limit.

    Raises ValueError when the excerpt is silent through a chain.
    """
    start, seconds = excerpt
    lead = min(LEAD_SECONDS, start)
    filters = [build_chain(chain, measured, models_dir) for chain in chains]
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="podio_") as tmp, \
            ThreadPoolExecutor(max_workers=2) as both:
        working = [Path(tmp) / name for name in (FIRST, SECOND)]

        def through(index: int) -> tuple[float, float]:
            return ffmpeg.parse_loudness(ffmpeg.run(ffmpeg.excerpt_command(
                source, filters[index], working[index],
                start=start, seconds=seconds, lead=lead,
            )))

        loudness = list(both.map(through, range(2)))
        if any(integrated <= NO_LOUDNESS_LUFS for integrated, _ in loudness):
            raise ValueError(
                f"the excerpt at {start:g} s of {source.name} is silent through "
                f"the chain: there is no loudness to match the pair at"
            )
        gains = [TARGET_LUFS - integrated for integrated, _ in loudness]
        # One peak over the limit lowers both, so that they stay matched.
        over = max(
            peak + gain - TRUE_PEAK_LIMIT_DB
            for (_, peak), gain in zip(loudness, gains, strict=True)
        )
        gains = [gain - max(0.0, over) for gain in gains]

        def matched(index: int) -> float:
            destination = directory / (FIRST, SECOND)[index]
            with ffmpeg.whole(destination) as written:
                return ffmpeg.parse_loudness(ffmpeg.run(ffmpeg.gain_command(
                    working[index], gains[index], written,
                )))[0]

        one, other = both.map(matched, range(2))
    return Pair(directory / FIRST, directory / SECOND, abs(one - other))
