"""The debug steps, run against the real ffmpeg."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from podio import ffmpeg
from podio.clean import measure_chain
from podio.cli import main
from podio.config import Censor, Take

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)

RIG = """
[[stage]]
name = "highpass"
f = 80

[[stage]]
name = "compressor"
threshold_db = -18
ratio = 3
"""

def make_take(path: Path):
    """A quiet steady tone with a little pink noise under it."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=f=1000:d=20:sample_rate=44100",
            "-f", "lavfi", "-i", "anoisesrc=d=20:c=pink:a=0.001:s=1",
            "-filter_complex",
            "[0:a]volume=-20dB[tone];[tone][1:a]amix=inputs=2:normalize=0[out]",
            "-map", "[out]", "-ac", "1", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


def loudness_of(path: Path) -> tuple[float, float]:
    output = ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"]
    )
    return ffmpeg.parse_loudness(output)


@pytest.fixture
def episode(tmp_path):
    (tmp_path / "rigs").mkdir()
    (tmp_path / "rigs" / "alex.toml").write_text(RIG)
    make_take(tmp_path / "alex.wav")
    return tmp_path


def clean(episode: Path, *extra: str) -> int:
    return main(["debug", "clean", str(episode / "alex.wav"),
                 "--rigs", str(episode / "rigs"), *extra])


def test_a_cleaned_take_lands_at_delivery_loudness(episode):
    assert clean(episode) == 0

    integrated, peak = loudness_of(episode / "alex_cleaned.wav")
    assert integrated == pytest.approx(-16.0, abs=0.5)
    assert peak <= -1.0


def test_the_cleaned_take_is_24_bit_48k_mono(episode):
    clean(episode)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_name,sample_rate,channels", "-of", "csv=p=0",
         str(episode / "alex_cleaned.wav")],
        capture_output=True, text=True, check=True,
    )
    assert probe.stdout.strip() == "pcm_s24le,48000,1"


def test_a_dry_run_measures_but_writes_nothing(episode, capsys):
    assert clean(episode, "--dry-run") == 0
    assert sorted(p.name for p in episode.iterdir()) == ["alex.wav", "rigs"]
    assert "chain highpass=f=80" in capsys.readouterr().err


#: The room of the takes below: a 1 kHz tone with its peak at -62 dBFS.
ROOM_DB = -65.0
ROOM = f"{10 ** (-62 / 20):.6f}*sin(2*PI*1000*t)"
#: A voice that stops for 0.4 s in each 2 s: no whole second is without it.
TALK = "0.1*sin(2*PI*220*t)*lt(mod(t,2),1.6)"


def floor_of(path: Path, expression: str) -> float:
    """The noise floor podio measures for 20 s of `expression`."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            # Quoted: the expression has commas, and lavfi reads a bare one as
            # the end of the filter.
            "-i", f"aevalsrc='{expression}':s=48000:d=20",
            "-c:a", "pcm_s24le", str(path),
        ],
        check=True,
    )
    measured, _ = measure_chain(Take(path.stem, path, [], Censor()), Path(""))
    return measured.floor_db


def test_the_floor_of_a_take_that_talks_most_of_the_time_is_the_room(tmp_path):
    """A person who talks most of the time leaves short pauses and no whole
    second of quiet. The floor is the room in the pauses, not the voice."""
    floor = floor_of(tmp_path / "josh.wav", f"{TALK}+{ROOM}")
    assert floor == pytest.approx(ROOM_DB, abs=1.0)


def make_video(path: Path):
    """A tiny silent-ish clip: colour bars over a 200 Hz tone."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15:d=2",
            "-f", "lavfi", "-i", "sine=f=200:d=2",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ],
        check=True,
    )


def streams_of(path: Path) -> list[str]:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return probe.stdout.split()


def test_mux_puts_the_censored_audio_over_the_source_video(tmp_path):
    make_video(tmp_path / "episode.mp4")
    make_take(tmp_path / "alex_censored.wav")

    out = tmp_path / "episode_censored.mov"
    assert main(["debug", "mux", str(tmp_path / "episode.mp4"),
                 str(tmp_path / "alex_censored.wav"), "--out", str(out)]) == 0
    # The picture is copied through, and the audio is what prep writes: PCM,
    # at 24 bits whatever the wav came as, since a delay or a pad has to run
    # as a filter and a filtered stream cannot be copied.
    assert streams_of(out) == ["mpeg4,video", "pcm_s24le,audio"]


def frames_of(path: Path) -> int:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return int(probe.stdout.strip())


def max_volume_of_head(path: Path, seconds: float) -> float:
    output = ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-t", str(seconds), "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"]
    )
    return float(output.split("max_volume:")[1].split("dB")[0])


def test_mux_keeps_every_frame_of_a_picture_that_outlasts_the_audio(tmp_path):
    make_video(tmp_path / "episode.mp4")  # 2 s at 15 fps
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=300:d=1",
         str(tmp_path / "short.wav")],
        check=True,
    )
    out = tmp_path / "episode_muxed.mov"

    assert main(["debug", "mux", str(tmp_path / "episode.mp4"),
                 str(tmp_path / "short.wav")]) == 0

    assert frames_of(tmp_path / "episode.mp4") == 30
    assert frames_of(out) == 30


def test_mux_delays_the_audio_by_the_frames_it_is_given(tmp_path):
    """Prep moves the audio by the rig's audio_delay_frames. Without the same
    here, a manifest corrected by hand gave a file out of step with prep's."""
    make_video(tmp_path / "episode.mp4")  # 15 fps: 3 frames are 0.2 s
    make_take(tmp_path / "alex_censored.wav")
    out = tmp_path / "delayed.mov"

    assert main(["debug", "mux", str(tmp_path / "episode.mp4"),
                 str(tmp_path / "alex_censored.wav"), "--out", str(out),
                 "--audio-delay-frames", "3"]) == 0

    assert max_volume_of_head(out, 0.15) < -60
    assert max_volume_of_head(tmp_path / "alex_censored.wav", 0.15) > -40
    assert frames_of(out) == 30


def test_mux_that_fails_leaves_no_file(tmp_path):
    make_take(tmp_path / "alex_censored.wav")
    (tmp_path / "episode.mp4").write_bytes(b"not a video")

    assert main(["debug", "mux", str(tmp_path / "episode.mp4"),
                 str(tmp_path / "alex_censored.wav")]) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "alex_censored.wav", "episode.mp4",
    ]


def test_mux_names_its_output_after_the_source_when_not_told(tmp_path):
    make_video(tmp_path / "episode.mp4")
    make_take(tmp_path / "alex_censored.wav")

    assert main(["debug", "mux", str(tmp_path / "episode.mp4"),
                 str(tmp_path / "alex_censored.wav")]) == 0
    assert (tmp_path / "episode_muxed.mov").exists()


class OneWordTranscriber:
    """Hears one word to bleep, from 1.0 s to 1.5 s."""

    def __init__(self, **_options):
        pass

    def transcribe(self, audio_path: str):
        from podio.manifest import Word
        return [Word(text="Damn!", start=1.0, end=1.5, confidence=0.9)]


@pytest.fixture
def one_word(monkeypatch, tmp_path):
    monkeypatch.setattr("podio.cli.WhisperXTranscriber", OneWordTranscriber)
    words = tmp_path / "words.toml"
    words.write_text('terms = ["damn"]\n')
    return ["--wordlist", str(words)]


def max_volume_between(path: Path, start: float, end: float) -> float:
    output = ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", f"atrim={start}:{end},volumedetect", "-f", "null", "-"]
    )
    return float(output.split("max_volume:")[1].split("dB")[0])


def test_censor_bleeps_a_wav_and_touches_nothing_else(tmp_path, one_word, capsys):
    make_take(tmp_path / "alex.wav")

    assert main(["censor", str(tmp_path / "alex.wav"), *one_word]) == 0

    out = tmp_path / "alex_censored.wav"
    # The tone peaks at -16 dBFS; the take under it is a -38 dBFS sine.
    assert max_volume_between(out, 1.1, 1.4) == pytest.approx(-16.0, abs=0.5)
    assert max_volume_between(out, 3.0, 4.0) == pytest.approx(
        max_volume_between(tmp_path / "alex.wav", 3.0, 4.0), abs=0.2
    )
    # Not cleaned and not leveled: the loudness away from the span is the take's.
    assert streams_of(out) == ["pcm_s24le,audio"]
    err = capsys.readouterr().err
    assert "damn" in err and "1.03" in err


def test_censor_keeps_the_picture_of_a_video(tmp_path, one_word):
    make_video(tmp_path / "episode.mp4")

    assert main(["censor", str(tmp_path / "episode.mp4"), *one_word]) == 0

    out = tmp_path / "episode_censored.mov"
    assert streams_of(out) == ["mpeg4,video", "pcm_s24le,audio"]
    assert frames_of(out) == frames_of(tmp_path / "episode.mp4")


def test_censor_writes_where_it_is_told(tmp_path, one_word):
    make_take(tmp_path / "alex.wav")
    out = tmp_path / "bleeped.wav"

    assert main(["censor", str(tmp_path / "alex.wav"), "--out", str(out),
                 *one_word]) == 0
    assert out.exists()
    assert not (tmp_path / "alex_censored.wav").exists()


def test_censor_never_writes_over_its_source(tmp_path, one_word, capsys):
    make_take(tmp_path / "alex.wav")
    before = (tmp_path / "alex.wav").read_bytes()

    assert main(["censor", str(tmp_path / "alex.wav"),
                 "--out", str(tmp_path / "alex.wav"), *one_word]) == 1
    assert "name another with --out" in capsys.readouterr().err
    assert (tmp_path / "alex.wav").read_bytes() == before


def test_censor_refuses_a_bad_wordlist_before_it_transcribes(
    tmp_path, monkeypatch, capsys
):
    class NoTranscriber:
        def __init__(self, **_options):
            raise AssertionError("transcribed before the wordlist was read")

    monkeypatch.setattr("podio.cli.WhisperXTranscriber", NoTranscriber)
    make_take(tmp_path / "alex.wav")
    (tmp_path / "words.toml").write_text('term = ["damn"]\n')

    assert main(["censor", str(tmp_path / "alex.wav"),
                 "--wordlist", str(tmp_path / "words.toml")]) == 1
    assert "unknown setting term" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["alex.wav", "words.toml"]


def fails_after_writing(monkeypatch, target: str, path_argument: int):
    """Replace `target` with a writer that leaves part of its output, then fails."""
    def partial(*args, **_kwargs):
        Path(args[path_argument]).write_bytes(b"part of a file")
        raise RuntimeError("ffmpeg stopped")
    monkeypatch.setattr(target, partial)


def test_debug_clean_that_fails_leaves_no_file(episode, monkeypatch):
    fails_after_writing(monkeypatch, "podio.clean.level", 2)
    assert clean(episode) == 1
    assert sorted(p.name for p in episode.iterdir()) == ["alex.wav", "rigs"]


def test_debug_bleep_that_fails_leaves_no_file(tmp_path, monkeypatch):
    make_take(tmp_path / "alex.wav")
    (tmp_path / "m.json").write_text('{"spans": []}')
    fails_after_writing(monkeypatch, "podio.cli.render_file", 2)
    assert main(["debug", "bleep", str(tmp_path / "alex.wav"), str(tmp_path / "m.json"),
                 "--out", str(tmp_path / "out.wav")]) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["alex.wav", "m.json"]


def test_debug_normalize_that_fails_leaves_no_file(tmp_path, monkeypatch):
    make_take(tmp_path / "alex.wav")
    fails_after_writing(monkeypatch, "podio.ffmpeg.normalize", 1)
    assert main(["debug", "normalize", str(tmp_path / "alex.wav"),
                 "--out", str(tmp_path / "out.wav")]) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["alex.wav"]


def test_debug_detect_writes_both_files_or_neither(tmp_path, monkeypatch):
    make_take(tmp_path / "alex.wav")
    monkeypatch.setattr("podio.cli.WhisperXTranscriber", OneWordTranscriber)

    def broken(_self, indent=2):
        raise ValueError("no transcript")
    monkeypatch.setattr("podio.manifest.Transcript.to_json", broken)

    assert main(["debug", "detect", str(tmp_path / "alex.wav"),
                 "--out", str(tmp_path / "alex_manifest.json")]) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["alex.wav"]


def make_line(path: Path):
    """Three seconds of quiet room, a second of a low tone in the middle of
    it, and a click as loud as the tone half a second after that."""
    room = "anoisesrc=d=3:c=pink:a=0.0005:s=1:sample_rate=48000"
    tone = "sine=f=300:d=1:sample_rate=48000,volume=-20dB,adelay=1000"
    click = "sine=f=6000:d=0.01:sample_rate=48000,volume=-20dB,adelay=2500"
    inputs = [room, tone, click]
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            *(arg for source in inputs for arg in ("-f", "lavfi", "-i", source)),
            "-filter_complex", f"amix=inputs={len(inputs)}:normalize=0:duration=first",
            "-ac", "1", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


def speech_of(path: Path, capsys) -> dict:
    assert main(["speech", str(path)]) == 0
    return json.loads(capsys.readouterr().out)


def test_speech_prints_the_bounds_of_the_voice_and_leaves_the_click_out(
    tmp_path, capsys
):
    make_line(tmp_path / "intro.wav")

    found = speech_of(tmp_path / "intro.wav", capsys)

    assert found["version"] == 1
    assert found["file"] == str(tmp_path / "intro.wav")
    # The tone is from 1.0 s to 2.0 s; the handle is 0.1 s.
    assert found["speech"]["start"] == pytest.approx(0.9, abs=0.02)
    assert found["speech"]["end"] == pytest.approx(2.1, abs=0.02)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["intro.wav"]


def test_speech_gives_the_same_answer_every_time(tmp_path, capsys):
    make_line(tmp_path / "intro.wav")

    assert speech_of(tmp_path / "intro.wav", capsys) == speech_of(
        tmp_path / "intro.wav", capsys
    )


def test_speech_says_null_for_a_recording_of_silence(tmp_path, capsys):
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", "anullsrc=r=48000:cl=mono", "-t", "1", "-c:a", "pcm_s16le",
         str(tmp_path / "nothing.wav")],
        check=True,
    )

    assert speech_of(tmp_path / "nothing.wav", capsys)["speech"] is None


@pytest.mark.parametrize("rate, channels", [(48000, 1), (44100, 2)])
def test_the_end_of_the_speech_is_not_past_the_end_of_the_file(
    tmp_path, capsys, rate, channels
):
    """A tone to the last sample of a file that ends inside a 10 ms window."""
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", f"sine=f=300:sample_rate={rate}", "-t", "1.005",
         "-ac", str(channels), "-c:a", "pcm_s16le", str(tmp_path / "cut.wav")],
        check=True,
    )

    assert speech_of(tmp_path / "cut.wav", capsys)["speech"] == {
        "start": 0.0, "end": 1.005,
    }


def test_speech_of_a_file_that_is_not_there_is_an_error(tmp_path, capsys):
    assert main(["speech", str(tmp_path / "gone.wav")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "no file at" in captured.err
