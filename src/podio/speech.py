"""Where the speech of a recording starts and ends.

A recording made to be cut in has room before the first word and after the
last: a breath, a mouse click, the hand that reaches for the key. Finding the
speech is level arithmetic on short windows, with no model: the same file
gives the same bounds.

Level alone cannot tell a breath from the edge of a word. Both are quiet. So
the bounds are found in three steps, each on what tells them apart:

1. Voice. Between 100 Hz and 1 kHz a voice is at its strongest, and a breath
   and a click have little. The windows that are loud there, for long enough
   to be a word, are the voiced speech.
2. Consonants. An "s" before the first vowel, or a "t" let go after the last
   one, has little in that band. Over the whole band it is as loud as
   speech, and it is next to the voice. Sound that loud and that close is
   part of the word. A breath is neither.
3. Soft edges. A word ends in a fall, not a step, and an "f" or an "h" is
   no louder than a breath. The bound follows the sound outward while it
   goes on without a break.

A handle is then left on each side.

Each level is judged against the loud windows of its own track. So a
recording with no speech in it has no speech level to be judged against: a
steady noise is taken for speech from end to end, and a breath alone is
taken for speech too.
"""

import math
from collections.abc import Iterable
from pathlib import Path

from . import ffmpeg

#: The windows the levels are taken over. The burst of a stop is this long; a
#: breath and a vowel are tens of them.
WINDOW_SECONDS = ffmpeg.SPEECH_WINDOW_SAMPLES / ffmpeg.WORKING_RATE

# The numbers below were measured on three voice-over takes of one speaker,
# cleaned and levelled by prep. Each level is in dB from the speech level of
# its track.

#: The speech level of a track is the mean power of the windows this close
#: to its loudest. Not the loudest window, which one plosive sets, and not a
#: mean of the file, which falls with every second of room around the speech.
LOUD_SPAN_DB = 20.0
#: A window of the voice band is voiced when it is this close to that band's
#: speech level. Every word reached +2 dB or more. The loudest other sound,
#: a bump, reached -23 dB for 10 ms; a breath and a click stayed under -27 dB.
VOICED_BELOW_DB = 15.0
#: Voiced windows with no more than this between them are one stretch of
#: speech, and a consonant with no more than this between it and the voice is
#: part of its word: the gap is the closure of a stop. Measured: 60 ms after
#: an "s", 30 ms before a final burst. A breath or a click was 200 ms or more
#: from the nearest word.
JOIN_SECONDS = 0.12
#: The same gap in windows: the windows that lie between the two sounds, so
#: neither the end of the one nor the start of the other is counted.
JOIN_WINDOWS = round(JOIN_SECONDS / WINDOW_SECONDS)
#: A stretch with less voice than this is a knock, not a word.
MIN_VOICED_SECONDS = 0.05
#: Sound over the whole band is a consonant when it is this close to the
#: speech level. Measured: an "s" at +1 dB and a final burst at -6 dB, and
#: the loudest breath at -24 dB.
CONSONANT_BELOW_DB = 20.0
#: Sound that goes on from the word without a break is followed down to here:
#: the fall of the last sound, and a consonant too soft for the rule above.
#: The room of the noisiest take was at -36 dB.
SOFT_BELOW_DB = 30.0
#: Left on each side, so that no word is clipped. After the fall was followed,
#: the sound took up to 80 ms more to reach the level of the room.
HANDLE_SECONDS = 0.10


def mean_level(levels: Iterable[float]) -> float:
    """The level of the mean power of `levels`, in dB: `-inf` for none, or for
    silence in all of them."""
    powers = [10 ** (level / 10) for level in levels]
    mean = sum(powers) / len(powers) if powers else 0.0
    return 10 * math.log10(mean) if mean > 0 else -math.inf


def speech_level(levels: list[float]) -> float:
    """The level of the loud windows of a track, in dB: `-inf` when it has none."""
    loudest = max(levels, default=-math.inf)
    if loudest == -math.inf:
        return -math.inf
    return mean_level(level for level in levels if level >= loudest - LOUD_SPAN_DB)


def voiced_windows(voice: list[float]) -> list[int]:
    """The windows of voiced speech, in order: none for no speech.

    Voiced windows are grouped where the gaps between them are short. A
    group with too little voice to be a word is left out.
    """
    level = speech_level(voice)
    if level == -math.inf:
        return []
    groups: list[list[int]] = []
    for index, window in enumerate(voice):
        if window < level - VOICED_BELOW_DB:
            continue
        if groups and index - groups[-1][-1] - 1 <= JOIN_WINDOWS:
            groups[-1].append(index)
        else:
            groups.append([index])
    enough = round(MIN_VOICED_SECONDS / WINDOW_SECONDS)
    return [index for group in groups if len(group) >= enough for index in group]


def _outward(levels: list[float], edge: int, step: int, least: float, gap: int) -> int:
    """Move `edge` outward over the windows at `least` or louder.

    `step` is -1 towards the start and +1 towards the end. A window counts
    when no more than `gap` windows lie between it and the edge as it then
    is: a `gap` of 0 follows sound with no break in it, a longer one crosses
    that much quiet.
    """
    index = edge + step
    while 0 <= index < len(levels) and abs(index - edge) - 1 <= gap:
        if levels[index] >= least:
            edge = index
        index += step
    return edge


def speech_bounds(
    full: list[float], voice: list[float], samples: int
) -> tuple[float, float] | None:
    """The start and the end of the speech, in seconds, or None for no speech.

    `full` and `voice` are the levels, in dB, of the same windows of one
    recording: over the whole band, and in the voice band. `samples` is the
    length of that recording at the working rate. Its last window can be a
    short one, and the end of the speech is never after the end of the
    recording.
    """
    if len(full) != len(voice):
        raise ValueError(
            f"the two level tracks are not of one recording: {len(full)} "
            f"windows and {len(voice)}"
        )
    whole = len(full) * ffmpeg.SPEECH_WINDOW_SAMPLES
    if not whole - ffmpeg.SPEECH_WINDOW_SAMPLES < samples <= whole:
        raise ValueError(
            f"{len(full)} windows are not the windows of a recording of "
            f"{samples} samples"
        )
    voiced = voiced_windows(voice)
    if not voiced:
        return None
    level = speech_level(full)
    first, last = (
        _outward(
            full,
            _outward(full, edge, step, level - CONSONANT_BELOW_DB, JOIN_WINDOWS),
            step, level - SOFT_BELOW_DB, 0,
        )
        for edge, step in zip((voiced[0], voiced[-1]), (-1, 1), strict=True)
    )
    start = max(0.0, first * WINDOW_SECONDS - HANDLE_SECONDS)
    end = (last + 1) * WINDOW_SECONDS + HANDLE_SECONDS
    # Whole windows: the hundredths are all there is to say. Only the end of
    # the recording is not on a window, and it is given in whole milliseconds,
    # rounded down so that it is not past the last sample.
    length = samples * 1000 // ffmpeg.WORKING_RATE / 1000
    return round(start, 2), min(round(end, 2), length)


def find(source: Path) -> tuple[float, float] | None:
    """The speech bounds of the first audio stream of `source`."""
    full, voice = (
        ffmpeg.run_stdout(ffmpeg.speech_levels_command(source, voice_band=band))
        for band in (False, True)
    )
    return speech_bounds(
        ffmpeg.parse_window_levels(full),
        ffmpeg.parse_window_levels(voice),
        ffmpeg.parse_window_samples(full),
    )
