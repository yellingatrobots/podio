"""Speech bounds from window levels: no audio and no ffmpeg."""

import math

import pytest

from podio.ffmpeg import SPEECH_WINDOW_SAMPLES, WORKING_RATE
from podio.speech import (
    HANDLE_SECONDS,
    JOIN_SECONDS,
    WINDOW_SECONDS,
    speech_bounds,
    speech_level,
)

ROOM = -60.0
SILENT = -math.inf


def track(*parts: tuple[float, float]) -> list[float]:
    """A level per window: each part is its length in seconds and its level."""
    return [
        level
        for seconds, level in parts
        for _ in range(round(seconds / WINDOW_SECONDS))
    ]


def bounds(full: list[float], voice: list[float]) -> tuple[float, float] | None:
    """The speech bounds of a recording that ends on a whole window."""
    return speech_bounds(full, voice, len(full) * SPEECH_WINDOW_SAMPLES)


def test_the_bounds_are_the_speech_with_a_handle_on_each_side():
    levels = track((1.0, ROOM), (1.0, 0.0), (1.0, ROOM))

    assert bounds(levels, levels) == pytest.approx(
        (1.0 - HANDLE_SECONDS, 2.0 + HANDLE_SECONDS)
    )


def test_the_handle_stops_at_the_ends_of_the_recording():
    levels = track((0.05, ROOM), (1.0, 0.0), (0.05, ROOM))

    assert bounds(levels, levels) == pytest.approx((0.0, 1.1))


def test_a_breath_before_and_after_the_speech_is_outside():
    """Quiet over the whole band, quieter in the voice band, and a gap from the
    word: nothing brings it in."""
    def with_breath_at(level: float) -> list[float]:
        return track(
            (0.3, ROOM), (0.3, level), (0.2, ROOM), (1.0, 0.0),
            (0.3, ROOM), (0.3, level), (0.3, ROOM),
        )

    assert bounds(with_breath_at(-25.0), with_breath_at(-35.0)) == (
        pytest.approx((0.7, 1.9))
    )


def test_a_sound_as_loud_as_speech_with_no_voice_in_it_is_outside():
    """A hiss, or a run of clicks: loud over the whole band for as long as a
    word, and away from the speech."""
    full = track((0.5, ROOM), (1.0, 0.0), (1.0, ROOM), (0.3, 0.0), (0.5, ROOM))
    voice = track((0.5, ROOM), (1.0, 0.0), (1.0, ROOM), (0.3, -30.0), (0.5, ROOM))

    assert bounds(full, voice) == pytest.approx((0.4, 1.6))


def test_a_consonant_before_the_first_vowel_is_inside():
    """An "s", the closure of a "t", then the voice: the "s" has no voice in
    it, and the word starts with it all the same."""
    full = track((0.5, ROOM), (0.1, 0.0), (0.06, ROOM), (0.5, 0.0), (0.5, ROOM))
    voice = track((0.5, ROOM), (0.1, -30.0), (0.06, ROOM), (0.5, 0.0), (0.5, ROOM))

    start, _ = bounds(full, voice)

    assert start == pytest.approx(0.5 - HANDLE_SECONDS)


def test_a_burst_after_the_last_vowel_is_inside():
    full = track((0.5, ROOM), (0.5, 0.0), (0.04, ROOM), (0.03, -8.0), (0.5, ROOM))
    voice = track((0.5, ROOM), (0.5, 0.0), (0.04, ROOM), (0.03, -30.0), (0.5, ROOM))

    _, end = bounds(full, voice)

    assert end == pytest.approx(1.07 + HANDLE_SECONDS)


def test_a_loud_sound_far_from_the_word_is_not_its_consonant():
    full = track((0.5, ROOM), (0.1, 0.0), (0.3, ROOM), (0.5, 0.0), (0.5, ROOM))
    voice = track((0.5, ROOM), (0.1, -30.0), (0.3, ROOM), (0.5, 0.0), (0.5, ROOM))

    start, _ = bounds(full, voice)

    assert start == pytest.approx(0.9 - HANDLE_SECONDS)


def test_a_consonant_is_joined_across_the_whole_join_and_no_more():
    """The join is the quiet between the two sounds: the voice ends at 1.00 s,
    and a release that starts 120 ms later is still of the word."""
    def release_after(gap: float) -> tuple[list[float], list[float]]:
        parts = (0.5, ROOM), (0.5, 0.0), (gap, ROOM)
        return (
            track(*parts, (0.03, -8.0), (0.5, ROOM)),
            track(*parts, (0.03, -30.0), (0.5, ROOM)),
        )

    _, at_the_join = bounds(*release_after(JOIN_SECONDS))
    _, past_the_join = bounds(*release_after(JOIN_SECONDS + WINDOW_SECONDS))

    assert at_the_join == pytest.approx(1.0 + JOIN_SECONDS + 0.03 + HANDLE_SECONDS)
    assert past_the_join == pytest.approx(1.0 + HANDLE_SECONDS)


def test_a_consonant_before_the_voice_is_joined_by_the_same_rule():
    def onset_before(gap: float) -> tuple[list[float], list[float]]:
        after = (gap, ROOM), (0.5, 0.0), (0.5, ROOM)
        return (
            track((0.5, ROOM), (0.03, 0.0), *after),
            track((0.5, ROOM), (0.03, -30.0), *after),
        )

    at_the_join, _ = bounds(*onset_before(JOIN_SECONDS))
    past_the_join, _ = bounds(*onset_before(JOIN_SECONDS + WINDOW_SECONDS))

    assert at_the_join == pytest.approx(0.5 - HANDLE_SECONDS)
    assert past_the_join == pytest.approx(0.53 + JOIN_SECONDS + WINDOW_SECONDS - HANDLE_SECONDS)


def test_voiced_sounds_are_one_stretch_across_the_whole_join_and_no_more():
    """Two sounds too short to be a word each are a word together, when the
    quiet between them is no longer than the join."""
    def two_short_sounds(gap: float) -> list[float]:
        return track((0.5, ROOM), (0.03, 0.0), (gap, ROOM), (0.03, 0.0), (0.5, ROOM))

    joined = two_short_sounds(JOIN_SECONDS)
    apart = two_short_sounds(JOIN_SECONDS + WINDOW_SECONDS)

    assert bounds(joined, joined) == pytest.approx(
        (0.5 - HANDLE_SECONDS, 0.56 + JOIN_SECONDS + HANDLE_SECONDS)
    )
    assert bounds(apart, apart) is None


def test_the_fall_of_the_last_sound_is_followed_down():
    levels = track(
        (0.5, ROOM), (0.5, 0.0), (0.05, -12.0), (0.05, -22.0), (0.05, -28.0),
        (0.05, -40.0), (0.5, ROOM),
    )

    _, end = bounds(levels, levels)

    assert end == pytest.approx(1.15 + HANDLE_SECONDS)


def test_a_soft_sound_is_followed_only_while_it_goes_on_without_a_break():
    levels = track(
        (0.5, ROOM), (0.5, 0.0), (0.05, -28.0), (0.02, ROOM), (0.2, -28.0),
        (0.5, ROOM),
    )

    _, end = bounds(levels, levels)

    assert end == pytest.approx(1.05 + HANDLE_SECONDS)


def test_a_recording_with_no_sound_has_no_speech():
    levels = track((2.0, SILENT))

    assert bounds(levels, levels) is None
    assert bounds([], []) is None


def test_a_knock_is_not_speech():
    """Loud in the voice band, and too short to be a word."""
    levels = track((1.0, ROOM), (0.03, 0.0), (1.0, ROOM))

    assert bounds(levels, levels) is None


def test_a_knock_beside_speech_does_not_move_the_bounds():
    levels = track((0.5, ROOM), (1.0, 0.0), (1.0, ROOM), (0.03, 0.0), (0.5, ROOM))

    assert bounds(levels, levels) == pytest.approx((0.4, 1.6))


def test_silence_before_the_first_sound_is_not_a_level():
    """A capture device can hand over nothing at all before its first sample."""
    levels = track((2.0, SILENT), (1.0, 0.0), (1.0, ROOM))

    assert bounds(levels, levels) == pytest.approx((1.9, 3.1))


def test_the_speech_level_is_set_by_the_loud_windows_only():
    """A second of room under the speech does not pull it down, and one
    window over it does not pull it up by much."""
    speech = track((1.0, -20.0))

    assert speech_level(speech + track((5.0, ROOM))) == pytest.approx(-20.0)
    assert speech_level(speech + [-10.0]) == pytest.approx(-19.6, abs=0.1)
    assert speech_level(track((1.0, SILENT))) == SILENT


def test_two_tracks_of_different_lengths_are_refused():
    with pytest.raises(ValueError, match="not of one recording"):
        speech_bounds([0.0, 0.0], [0.0], 2 * SPEECH_WINDOW_SAMPLES)


def test_the_end_is_never_past_the_end_of_a_recording_with_a_short_last_window():
    """1.005 s is 100 whole windows and half of one more: the speech goes on
    to the end of the recording, and the recording ends at 1.005 s."""
    levels = track((1.01, 0.0))

    assert speech_bounds(levels, levels, WORKING_RATE * 1005 // 1000) == (0.0, 1.005)


def test_the_end_of_the_recording_is_rounded_down_to_the_millisecond():
    levels = track((1.01, 0.0))
    samples = WORKING_RATE + SPEECH_WINDOW_SAMPLES - 1

    _, end = speech_bounds(levels, levels, samples)

    assert end == 1.009
    assert end <= samples / WORKING_RATE


def test_a_short_last_window_does_not_move_an_end_that_is_before_it():
    levels = track((0.2, 0.0), (0.81, ROOM))

    assert speech_bounds(levels, levels, WORKING_RATE * 1005 // 1000) == (
        pytest.approx((0.0, 0.2 + HANDLE_SECONDS))
    )


@pytest.mark.parametrize("samples", [
    100 * SPEECH_WINDOW_SAMPLES,
    101 * SPEECH_WINDOW_SAMPLES + 1,
])
def test_a_length_that_is_not_the_length_of_the_windows_is_refused(samples):
    levels = track((1.01, 0.0))

    with pytest.raises(ValueError, match="not the windows of a recording"):
        speech_bounds(levels, levels, samples)
