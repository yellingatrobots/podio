"""The profile of a take, measured by the real ffmpeg on takes made or damaged
in known ways."""

import functools
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from blood.judge.probes import profile as measure

EXCERPT_SECONDS = 8.0
PURPOSES = ("room", "typical", "loudest", "ess")

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)

SPEECH = Path(__file__).parent.parent / "test_audio" / "clean.m4a"


def db(amplitude: float) -> float:
    """The level of a sine of this peak."""
    return 20 * math.log10(amplitude / math.sqrt(2))


#: The room of the made takes: a 3 kHz tone, outside the voice band.
ROOM_AMPLITUDE = 0.001
ROOM = f"{ROOM_AMPLITUDE}*sin(2*PI*3000*t)"
#: A voice: a tone in the voice band and one in the middle of the vowels, at
#: half its peak. Their powers add.
VOICE = "(sin(2*PI*300*t)+0.5*sin(2*PI*1200*t))"
VOICE_OVER_PEAK_DB = 10 * math.log10(1.25)
#: A phrase of 1.8 s in each three.
WORDS = "lt(mod(t,3),1.8)"
#: The fall of each phrase: 100 ms of the low tone, far under the phrase.
FALL_AMPLITUDE = 0.005
FALL = f"{FALL_AMPLITUDE}*gte(mod(t,3),1.8)*lt(mod(t,3),1.9)*sin(2*PI*300*t)"


def made(path: Path, expression: str, seconds: float) -> Path:
    """A 16-bit take of `expression`, as a microphone would have recorded it."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            # Quoted: the expression has commas, and lavfi reads a bare one as
            # the end of the filter.
            "-i", f"aevalsrc='{expression}':s=48000:d={seconds}",
            "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )
    return path


def damaged(path: Path, filters: str) -> Path:
    """The recorded speech through `filters`, as a 24-bit take."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(SPEECH), "-af", filters, "-c:a", "pcm_s24le", str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture(scope="module")
def speech():
    """The profile of the recorded speech as it is."""
    return measure(SPEECH)


@pytest.fixture(scope="module")
def boosted(tmp_path_factory):
    """The profile of the recorded speech with 8 dB more at a frequency,
    measured once for each frequency."""
    directory = tmp_path_factory.mktemp("boosted")

    @functools.cache
    def profile(frequency: int):
        return measure(damaged(
            directory / f"{frequency}.wav", f"equalizer=f={frequency}:t=q:w=1:g=8"
        ))

    return profile


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    """The profile of ten phrases at one level, each with its fall, in a
    room."""
    path = tmp_path_factory.mktemp("talk") / "talk.wav"
    return measure(made(path, f"0.1*{WORDS}*{VOICE}+{FALL}+{ROOM}", 30))


#: The long take below, in seconds: phrases all through but for one long
#: pause, a passage four times as loud, and one with a 7 kHz tone in its
#: phrases.
LOUD = (9, 18)
SHARP = (18, 27)
PAUSE = (27, 33)
LONG_SECONDS = 42


@pytest.fixture(scope="module")
def long(tmp_path_factory):
    """The profile of the long take."""
    loud = f"(0.05+0.15*gte(t,{LOUD[0]})*lt(t,{LOUD[1]}))"
    sharp = f"0.05*gte(t,{SHARP[0]})*lt(t,{SHARP[1]})*sin(2*PI*7000*t)"
    spoken = f"(1-gte(t,{PAUSE[0]})*lt(t,{PAUSE[1]}))*{WORDS}"
    path = tmp_path_factory.mktemp("long") / "long.wav"
    return measure(made(
        path, f"{spoken}*({loud}*{VOICE}+{sharp})+{ROOM}", LONG_SECONDS
    ))


def test_the_speech_level_is_the_level_of_the_words(talk):
    assert talk.speech_db == pytest.approx(db(0.1) + VOICE_OVER_PEAK_DB, abs=0.3)


def test_the_room_and_the_floor_are_the_level_of_the_pauses(talk):
    assert talk.room_db == pytest.approx(db(ROOM_AMPLITUDE), abs=0.3)
    assert talk.floor_db == pytest.approx(db(ROOM_AMPLITUDE), abs=0.3)


def test_the_softest_speech_is_the_fall_of_the_words(talk):
    """Over the room, under the voice, and beside it."""
    assert talk.soft_db == pytest.approx(db(FALL_AMPLITUDE), abs=0.5)


def test_a_boost_at_one_frequency_is_read_in_the_band_it_is_in(speech, boosted):
    for frequency, band in [
        (110, "boom"), (280, "mud"), (3300, "presence"), (7000, "sibilance"),
        (11000, "air"),
    ]:
        tone = boosted(frequency).tone

        # Less than the 8 dB at the frequency: a band is wider than the boost,
        # and the middle band it is weighed against is lifted a little with it.
        risen = {name: tone[name] - speech.tone[name] for name in speech.tone}
        assert 3.0 < risen[band] <= 8.0, band
        assert max(risen, key=risen.get) == band


def test_a_sharper_s_is_read_as_one(speech, boosted):
    assert 5.0 < boosted(7000).ess_db - speech.ess_db <= 8.0


def test_a_take_with_no_speech_is_refused(tmp_path):
    silent = tmp_path / "silent.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", "anullsrc=r=48000:cl=mono:d=2", "-c:a", "pcm_s16le", str(silent)],
        check=True,
    )

    with pytest.raises(ValueError, match=r"^no speech in silent\.wav: [^\n]+$"):
        measure(silent)


def test_a_take_with_no_pause_has_no_room_and_no_soft_speech(tmp_path):
    profile = measure(made(tmp_path / "drone.wav", "0.1*sin(2*PI*300*t)", 2))

    assert profile.room_db is None
    assert profile.soft_db is None


def test_a_band_under_the_last_bit_of_a_16_bit_take_is_still_measured(tmp_path):
    """Five octaves over a 300 Hz tone there is only what 16 bits made of
    it. Filtered in 16 bits, that is silence, and a tone with no level. The
    tone comes and goes slowly: a tone that starts at once has a click in
    every band."""
    slowly = "min(1,min(4*t,4*(2-t)))"
    profile = measure(made(
        tmp_path / "drone.wav", f"0.1*{slowly}*sin(2*PI*300*t)", 2
    ))

    assert math.isfinite(profile.tone["air"])
    assert profile.tone["air"] < -40.0


def test_a_take_too_short_for_ten_phrases_has_no_spread(speech):
    assert speech.spread_db is None


def test_the_spread_is_how_far_the_loud_passage_is_over_the_rest(long):
    assert long.spread_db == pytest.approx(db(0.2) - db(0.05), abs=0.5)


def test_a_take_shorter_than_an_excerpt_is_the_excerpt_for_every_purpose(speech):
    assert speech.excerpts == dict.fromkeys(PURPOSES, (0.0, 5.31))


def overlap(excerpt: tuple[float, float], span: tuple[float, float]) -> float:
    """The seconds an excerpt and a span of the take have in common."""
    start, seconds = excerpt
    return max(0.0, min(start + seconds, span[1]) - max(start, span[0]))


def test_the_loudest_excerpt_is_in_the_loud_passage(long):
    assert overlap(long.excerpts["loudest"], LOUD) == EXCERPT_SECONDS


def test_the_ess_excerpt_is_in_the_passage_with_the_sharp_sound(long):
    assert overlap(long.excerpts["ess"], SHARP) == EXCERPT_SECONDS


def test_the_room_excerpt_holds_the_long_pause_and_speech_beside_it(long):
    excerpt = long.excerpts["room"]

    assert overlap(excerpt, PAUSE) >= 2.0
    assert EXCERPT_SECONDS - overlap(excerpt, PAUSE) >= 2.0


def test_the_typical_excerpt_is_speech_at_the_usual_level(long):
    """Not the loud passage, and not the pause."""
    excerpt = long.excerpts["typical"]

    assert overlap(excerpt, LOUD) == 0.0
    assert overlap(excerpt, PAUSE) == 0.0
