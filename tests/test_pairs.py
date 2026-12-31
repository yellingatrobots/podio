"""A pair to compare by ear, rendered by the real ffmpeg."""

import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from blood.judge.probes import RIGS, measure, probe

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)

SPEECH = Path(__file__).parent.parent / "test_audio" / "clean.m4a"
CHAIN = tomllib.loads((RIGS / "default.toml").read_text())["stage"]


def write(lever, chain, value):
    return probe("write", dict(lever=lever, chain=chain, value=value))


def render(source, chains, clip, directory, floor=-60.0):
    probe("pairs", dict(source=str(source), first=chains[0], second=chains[1], floor=floor,
                        start=clip[0], seconds=clip[1], directory=str(directory)))
    return SimpleNamespace(first=directory / "first.wav", second=directory / "second.wav")


def levels(path: Path) -> list[float]:
    """The level of every 10 ms of a file."""
    output = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-af",
        ("aresample=48000,asetnsamples=n=480:p=0,astats=metadata=1:reset=1,"
         "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-"), "-f", "null", "-",
    ], text=True, timeout=30)
    return [float(line.split("=")[1]) for line in output.splitlines() if "RMS_level=" in line]


def shape(path: Path) -> str:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_name,sample_rate,channels:format=duration", "-of", "csv=p=0",
         str(path)],
        capture_output=True, text=True, check=True,
    )
    return " ".join(probe.stdout.split())


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    """The recorded speech, six times over: 32 seconds of it."""
    path = tmp_path_factory.mktemp("talk") / "talk.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-stream_loop", "5",
         "-i", str(SPEECH), "-ar", "48000", "-c:a", "pcm_s24le", str(path)],
        check=True,
    )
    return path


def test_no_peak_of_a_pair_is_over_the_limit_and_both_are_lowered_alike(
    talk, tmp_path
):
    """Speech with no compressor: at the delivery loudness its peaks would
    be over the limit, and there is no limiter to catch them."""
    chains = (
        write("compression", CHAIN, 1.0),
        write("compression", CHAIN, 6.0),
    )

    pair = render(talk, chains, (10.0, 8.0), tmp_path)

    first, second = measure(pair.first), measure(pair.second)
    assert max(first.true_peak_db, second.true_peak_db) == pytest.approx(-1.0, abs=0.2)
    assert first.integrated_lufs < -16.5
    assert abs(first.integrated_lufs - second.integrated_lufs) <= 0.3


def test_a_pair_with_room_under_the_limit_is_at_the_delivery_loudness(tmp_path):
    tone = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", "sine=f=440:d=12:sample_rate=48000", "-c:a", "pcm_s16le", str(tone)],
        check=True,
    )
    chains = (CHAIN, write("mud", CHAIN, -6.0))

    pair = render(tone, chains, (2.0, 8.0), tmp_path / "pair")

    assert measure(pair.first).integrated_lufs == pytest.approx(-16.0, abs=0.2)
    assert measure(pair.second).integrated_lufs == pytest.approx(-16.0, abs=0.2)


def test_the_excerpt_starts_where_it_is_asked_to_and_the_lead_is_cut_off(tmp_path):
    """A tone that starts 10 s into the take: the excerpt from there on
    starts with it, and the one from a second before with a second of
    quiet."""
    take = tmp_path / "take.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "aevalsrc='(0.0005+0.2*gte(t,10))*sin(2*PI*440*t)':s=48000:d=20",
         "-c:a", "pcm_s24le", str(take)],
        check=True,
    )
    plain = [spec for spec in CHAIN if spec["name"] == "highpass"]

    at = levels(render(take, (plain, plain), (10.0, 4.0), tmp_path / "at").first)
    before = levels(render(take, (plain, plain), (9.0, 4.0), tmp_path / "before").first)

    assert len(at) == len(before) == 400
    assert min(at[1:]) > max(before[:99]) + 40
    assert min(before[101:]) > max(before[:99]) + 40


def test_the_lead_is_no_longer_than_what_is_before_the_excerpt(talk, tmp_path):
    pair = render(talk, (CHAIN, CHAIN), (0.5, 4.0), tmp_path)

    assert shape(pair.first) == "pcm_s24le,48000,1 4.000000"


def test_a_threshold_over_the_floor_is_that_of_the_whole_take(talk, tmp_path):
    """The gate at 20 dB over a floor of -60 dB is closed on a room at
    -50 dB, and at 20 dB over a floor of -90 dB it is open on it."""
    gated = write("gate_threshold", write("gate_depth", CHAIN, -30.0), 21.0)
    room = tmp_path / "room.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "aevalsrc='(0.0045+0.2*lt(mod(t,4),2))*sin(2*PI*440*t)':s=48000:d=16",
         "-c:a", "pcm_s24le", str(room)],
        check=True,
    )

    def quiet(floor_db: float) -> float:
        """How far the pauses are under the tone."""
        pair = render(room, (gated, gated), (4.0, 8.0), tmp_path / f"{floor_db:g}", floor_db)
        heard = sorted(levels(pair.first))
        return heard[-1] - heard[len(heard) // 4]

    assert quiet(-60.0) > quiet(-90.0) + 20
