"""What a take measures as: its levels, the tone of its voice, where to listen.

A chain is set against the take it runs on. The profile is that take in the
numbers a setting can be read from: how far the speech is over the room, how
soft the softest of it is, where the voice is heavy or thin, how sharp its
"s" is, how even it is. All of it is measured on the raw take, before any
stage.

Every number is level arithmetic on the 10 ms windows speech.py finds the
speech with, by its rule for which of them are voiced. So the same file gives
the same profile, and a take with no speech has none.
"""

import math
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg
from .speech import JOIN_WINDOWS, WINDOW_SECONDS, mean_level, voiced_windows

#: The band every other band of a voice is weighed against: the middle of
#: the vowels.
MID = "mid"
#: The bands the tone of a voice is read in, in Hz, low edge and high edge.
#: Each is a thing a person hears and has a word for: a boomy voice, a muddy
#: or a boxy one, one with no presence, a sharp "s", no air.
BANDS: dict[str, tuple[int, int]] = {
    "boom": (80, 160),
    "mud": (200, 400),
    "box": (400, 800),
    MID: (800, 2000),
    "presence": (2000, 5000),
    "sibilance": (5000, 9000),
    "air": (9000, 16000),
}
#: A window further than this from the nearest voiced one is of the room. A
#: consonant is up to 120 ms from its vowel, and the fall of a word took up
#: to 80 ms more to reach the room (speech.py). A breath in a pause is in
#: these windows too, which is why the room is their median.
ROOM_SECONDS = 0.30
ROOM_WINDOWS = round(ROOM_SECONDS / WINDOW_SECONDS)
#: A window beside the voice is soft speech, not the room, when it is this
#: far over the room: a word end, an "f", an "h".
SOFT_OVER_ROOM_DB = 10.0
#: Where among the soft windows the softest speech is read: low enough to be
#: what a gate must still let through, and not the one softest window.
SOFT_PERCENTILE = 0.10
#: Where among the windows of the sibilance band the "s" is read: an "s" is a
#: small part of speech, and the sharp ones a small part of those.
ESS_PERCENTILE = 0.99
#: How even a voice is, is read from stretches this long: a phrase. A stretch
#: counts when this much of it is voice, so that a level is the level of
#: speech and not of one word in a pause.
STRETCH_SECONDS = 3.0
STRETCH_VOICED_SECONDS = 1.2
#: With fewer stretches than this the 10th and the 90th percentile are the
#: quietest and the loudest stretch, and say nothing about how even a voice is.
MIN_STRETCHES = 10
#: An excerpt to listen to: long enough for a few phrases, short enough to
#: hold two versions of it in the ear.
EXCERPT_SECONDS = 8.0
#: The start of an excerpt is looked for on whole seconds.
EXCERPT_STEP_SECONDS = 1.0
#: What an excerpt is picked for. `room`: a pause and the speech beside it,
#: where a gate and a denoiser are heard. `typical`: speech at the level of
#: the take. `loudest`: where a compressor works hardest. `ess`: the most
#: sharp "s".
PURPOSES = ("room", "typical", "loudest", "ess")

#: The same measures of voices that sound right, to set a take against: the
#: mean of six whole raw takes of two speakers, three each, each on a dynamic
#: microphone held close. In each of them one voice stayed within 2 dB of
#: itself from one episode to the next. Another kind of microphone, or one
#: further away, need not measure like this to be right.
REFERENCE_TONE: dict[str, float] = {
    "boom": -4.2,
    "mud": 1.6,
    "box": 3.7,
    "presence": -5.0,
    "sibilance": -15.8,
    "air": -23.3,
}
REFERENCE_ESS_DB = -10.7
REFERENCE_SPREAD_DB = 6.4


@dataclass(frozen=True)
class Profile:
    """One raw take, measured. Levels are in dB.

    `room_db`, `soft_db` and `spread_db` are None when the take has nothing
    to read them from: no pause long enough, no soft sound beside the voice,
    too little speech.
    """

    #: The noise floor, as prep measures it: what "floor+12" is resolved from.
    floor_db: float
    #: The level of the voiced speech.
    speech_db: float
    #: The level of the pauses: the median window away from any speech.
    room_db: float | None
    #: The softest speech: word ends and soft consonants. What a gate must
    #: let through.
    soft_db: float | None
    true_peak_db: float
    #: For each band but `mid`, how far the voice is over `mid` in it.
    tone: dict[str, float]
    #: The sharpest "s", from the level of the speech.
    ess_db: float
    #: How far the loud phrases are over the quiet ones.
    spread_db: float | None
    #: For each of PURPOSES, where to listen: (start, length), in seconds.
    excerpts: dict[str, tuple[float, float]]

    @property
    def clipped(self) -> bool:
        """Whether the take reaches full scale: its peaks are then cut off."""
        return self.true_peak_db >= 0.0


def _percentile(values: Iterable[float], fraction: float) -> float | None:
    """The value `fraction` of the way up `values`, or None for no values."""
    ordered = sorted(values)
    return ordered[int(len(ordered) * fraction)] if ordered else None


def _distances(voiced: list[int], count: int) -> list[int]:
    """For each of `count` windows, how many windows off the nearest voiced
    one is."""
    distance = [count] * count
    for index in voiced:
        distance[index] = 0
    for index in range(1, count):
        distance[index] = min(distance[index], distance[index - 1] + 1)
    for index in range(count - 2, -1, -1):
        distance[index] = min(distance[index], distance[index + 1] + 1)
    return distance


def _spread(full: list[float], voiced: list[int]) -> float | None:
    """The 90th percentile less the 10th of the speech level of the stretches."""
    length = round(STRETCH_SECONDS / WINDOW_SECONDS)
    enough = round(STRETCH_VOICED_SECONDS / WINDOW_SECONDS)
    stretches: dict[int, list[float]] = {}
    for index in voiced:
        stretches.setdefault(index // length, []).append(full[index])
    levels = [
        mean_level(windows) for windows in stretches.values() if len(windows) >= enough
    ]
    if len(levels) < MIN_STRETCHES:
        return None
    return _percentile(levels, 0.90) - _percentile(levels, 0.10)


def _running(values: Iterable[float]) -> list[float]:
    """The sum of `values` up to each one, from 0: a difference of two is the
    sum of what lies between them."""
    sums = [0.0]
    for value in values:
        sums.append(sums[-1] + value)
    return sums


def _excerpts(
    full: list[float],
    sibilance: list[float],
    distance: list[int],
    samples: int,
    speech_db: float,
    ess_level: float,
) -> dict[str, tuple[float, float]]:
    """Where to listen for each of PURPOSES.

    Each is the best stretch of EXCERPT_SECONDS by what it is for. They are
    picked one after the other, and a stretch that overlaps one already
    picked is left out while another can be had: four excerpts of one
    stretch would be one thing heard four times. A take no longer than an
    excerpt is the excerpt, whole, for each purpose: `samples` is its length,
    given in whole milliseconds, rounded down so that it is not past its end.
    """
    count = len(full)
    length = round(EXCERPT_SECONDS / WINDOW_SECONDS)
    if count <= length:
        whole = samples * 1000 // ffmpeg.WORKING_RATE / 1000
        return dict.fromkeys(PURPOSES, (0.0, whole))

    def power(level: float) -> float:
        return 10 ** (level / 10)

    windows = range(count)
    voiced = _running(distance[i] == 0 for i in windows)
    room = _running(
        distance[i] > ROOM_WINDOWS and full[i] > ffmpeg.SILENCE_LIMIT_DB
        for i in windows
    )
    loud = _running(power(level) for level in full)
    speech = _running(power(full[i]) if distance[i] == 0 else 0.0 for i in windows)
    sharp = _running(
        distance[i] <= JOIN_WINDOWS and sibilance[i] >= ess_level for i in windows
    )

    def within(sums: list[float], start: int) -> float:
        return sums[start + length] - sums[start]

    def off_typical(start: int) -> float:
        """How far the speech of a stretch is from the level of the take."""
        voice = within(voiced, start)
        if not voice:
            return math.inf
        return abs(10 * math.log10(within(speech, start) / voice) - speech_db)

    enough = length * STRETCH_VOICED_SECONDS / STRETCH_SECONDS
    # In this order. The loudest passage and the sharpest are where they are;
    # a pause beside speech is in many places, and typical speech in most.
    best: dict[str, Callable[[int], object]] = {
        "loudest": lambda start: within(loud, start),
        "ess": lambda start: within(sharp, start),
        "room": lambda start: min(within(room, start), within(voiced, start)),
        "typical": lambda start: (
            within(voiced, start) >= enough, -off_typical(start),
        ),
    }
    step = round(EXCERPT_STEP_SECONDS / WINDOW_SECONDS)
    starts = range(0, count - length + 1, step)
    picked: dict[str, int] = {}
    for purpose, score in best.items():
        free = [
            start for start in starts
            if all(abs(start - other) >= length for other in picked.values())
        ]
        picked[purpose] = max(free or starts, key=score)
    return {
        purpose: (round(picked[purpose] * WINDOW_SECONDS, 2), EXCERPT_SECONDS)
        for purpose in PURPOSES
    }


def _levels(command: list[str]) -> list[float]:
    return ffmpeg.parse_window_levels(ffmpeg.run_stdout(command))


def _full_levels(source: Path) -> tuple[list[float], int]:
    """The level of every window over the whole band, and the samples read."""
    output = ffmpeg.run_stdout(ffmpeg.speech_levels_command(source, voice_band=False))
    return ffmpeg.parse_window_levels(output), ffmpeg.parse_window_samples(output)


def measure(source: Path) -> Profile:
    """The profile of the first audio stream of `source`.

    Eleven passes over the take, each its own ffmpeg, all at the same time.
    On a take of 73 minutes the slowest pass took 17 s alone, and the eleven
    together 21 s on ten cores. Each report is turned into numbers as soon as
    it is there: as text, the reports of that take are 380 MB.

    Raises ValueError for a take with no speech in it.
    """
    source = Path(source)
    with ThreadPoolExecutor(max_workers=len(BANDS) + 4) as passes:
        full_pass = passes.submit(_full_levels, source)
        voice_pass = passes.submit(
            _levels, ffmpeg.speech_levels_command(source, voice_band=True)
        )
        band_passes = {
            name: passes.submit(_levels, ffmpeg.band_levels_command(source, band))
            for name, band in BANDS.items()
        }
        floor_pass = passes.submit(
            lambda: ffmpeg.parse_noise_floor(
                ffmpeg.run_stdout(ffmpeg.analyse_command(source))
            )
        )
        peak_pass = passes.submit(
            lambda: ffmpeg.parse_loudness(
                ffmpeg.run(ffmpeg.measure_command(source))
            )[1]
        )
    full, samples = full_pass.result()
    voice = voice_pass.result()
    voiced = voiced_windows(voice)
    if not voiced:
        raise ValueError(
            f"no speech in {source.name}: there is no voice to measure, and "
            f"nothing to set a chain against"
        )
    bands = {name: band.result() for name, band in band_passes.items()}
    floor_db = floor_pass.result()
    if not all(len(levels) == len(full) for levels in (voice, *bands.values())):
        raise RuntimeError(
            f"the passes over {source.name} did not read the same windows"
        )

    count = len(full)
    distance = _distances(voiced, count)
    speech_db = mean_level(full[i] for i in voiced)
    room_db = _percentile(
        (
            full[i] for i in range(count)
            if distance[i] > ROOM_WINDOWS and full[i] > ffmpeg.SILENCE_LIMIT_DB
        ),
        0.5,
    )
    quiet = floor_db if room_db is None else room_db
    soft_db = _percentile(
        (
            full[i] for i in range(count)
            if 0 < distance[i] <= JOIN_WINDOWS and full[i] > quiet + SOFT_OVER_ROOM_DB
        ),
        SOFT_PERCENTILE,
    )
    in_band = {name: mean_level(levels[i] for i in voiced) for name, levels in bands.items()}
    sibilance = bands["sibilance"]
    ess_level = _percentile(
        (sibilance[i] for i in range(count) if distance[i] <= JOIN_WINDOWS),
        ESS_PERCENTILE,
    )
    return Profile(
        floor_db=floor_db,
        speech_db=speech_db,
        room_db=room_db,
        soft_db=soft_db,
        true_peak_db=peak_pass.result(),
        tone={name: in_band[name] - in_band[MID] for name in BANDS if name != MID},
        ess_db=ess_level - speech_db,
        spread_db=_spread(full, voiced),
        excerpts=_excerpts(
            full, sibilance, distance, samples, speech_db, ess_level,
        ),
    )
