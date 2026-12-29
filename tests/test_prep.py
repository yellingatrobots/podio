"""`podio prep`: one file in, one file out, ready for the NLE."""

import shutil
import subprocess
from pathlib import Path

import pytest

from podio import ffmpeg
from podio.cli import main
from podio.manifest import Word
from podio.prep import threads_each
from podio.transcribe import THREADS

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


def make_take(path: Path, seconds: int = 8):
    """A quiet steady tone with a little pink noise under it."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=f=1000:d={seconds}:sample_rate=44100",
            "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=pink:a=0.001:s=1",
            "-filter_complex",
            "[0:a]volume=-20dB[tone];[tone][1:a]amix=inputs=2:normalize=0[out]",
            "-map", "[out]", "-ac", "1", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


def make_video(path: Path, seconds: int = 4):
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size=160x120:rate=15:d={seconds}",
            "-f", "lavfi", "-i", f"sine=f=200:d={seconds}",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ],
        check=True,
    )


def loudness_of(path: Path) -> tuple[float, float]:
    return ffmpeg.parse_loudness(ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"]
    ))


def streams_of(path: Path) -> list[str]:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.split()


class EmptyTranscriber:
    def __init__(self, **_kwargs):
        pass

    def transcribe(self, _audio_path):
        return []


class NoTranscriber:
    def __init__(self, **_kwargs):
        raise AssertionError("--no-bleep must not load WhisperX")


@pytest.fixture
def episode(tmp_path, monkeypatch):
    rigs = tmp_path / "rigs"
    rigs.mkdir()
    for name in ("ian", "josh"):
        (rigs / f"{name}.toml").write_text(RIG)
    monkeypatch.setattr("podio.prep.WhisperXTranscriber", EmptyTranscriber)
    episode = tmp_path / "ep"
    episode.mkdir()
    return episode


def prep(episode: Path, *argv: str) -> int:
    return main(["prep", "--rigs", str(episode.parent / "rigs"), *argv])


def test_a_wav_comes_out_a_wav_at_delivery_loudness_and_nothing_else(episode):
    make_take(episode / "ian.wav")

    assert prep(episode, str(episode / "ian.wav")) == 0

    out = episode / "ian_prepped.wav"
    integrated, peak = loudness_of(out)
    assert integrated == pytest.approx(-16.0, abs=0.5)
    assert peak <= -1.0
    assert sorted(p.name for p in episode.iterdir()) == ["ian.wav", "ian_prepped.wav"]


def test_a_video_comes_out_a_mov_with_its_picture_copied_and_pcm_audio(episode):
    make_video(episode / "ian.mp4")

    assert prep(episode, str(episode / "ian.mp4")) == 0

    out = episode / "ian_prepped.mov"
    assert streams_of(out) == ["mpeg4,video", "pcm_s24le,audio"]
    integrated, peak = loudness_of(out)
    assert integrated == pytest.approx(-16.0, abs=0.5)
    assert peak <= -1.0


def test_a_wav_beside_the_video_supplies_the_audio(episode):
    make_video(episode / "ian.mp4")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=d=4",
         "-ac", "1", str(episode / "ian.wav")],
        check=True,
    )
    # Digital silence has no noise floor: failing on it proves the wav was read.
    assert prep(episode, str(episode / "ian.mp4")) == 1


def test_no_bleep_never_loads_whisperx(episode, monkeypatch):
    monkeypatch.setattr("podio.prep.WhisperXTranscriber", NoTranscriber)
    make_take(episode / "ian.wav")

    assert prep(episode, "--no-bleep", str(episode / "ian.wav")) == 0
    assert (episode / "ian_prepped.wav").exists()


def test_keep_temp_keeps_the_intermediates(episode, tmp_path):
    make_take(episode / "ian.wav")
    kept = tmp_path / "kept"

    assert prep(episode, "--keep-temp", str(kept), str(episode / "ian.wav")) == 0

    names = {p.name for p in (kept / "ian").iterdir()}
    assert {"ian_cleaned.wav", "ian_censored.wav", "ian_manifest.json",
            "ian_transcript.json", "audio_analysis.toml"} <= names


def test_a_file_with_no_rig_stops_everything_before_any_work(episode):
    make_take(episode / "ian.wav")
    make_take(episode / "DJI_0042.wav")

    assert prep(episode, str(episode / "ian.wav"), str(episode / "DJI_0042.wav")) == 1
    assert not (episode / "ian_prepped.wav").exists()


def test_a_missing_file_stops_everything_before_any_work(episode):
    make_take(episode / "ian.wav")

    assert prep(episode, str(episode / "ian.wav"), str(episode / "josh.wav")) == 1
    assert not (episode / "ian_prepped.wav").exists()


def test_one_file_failing_does_not_stop_the_others(episode):
    make_take(episode / "ian.wav")
    (episode / "josh.wav").write_bytes(b"not audio")

    assert prep(episode, "-j", "1", str(episode / "josh.wav"), str(episode / "ian.wav")) == 1
    assert (episode / "ian_prepped.wav").exists()
    assert not (episode / "josh_prepped.wav").exists()


def test_files_run_in_parallel_processes(episode):
    # Separate processes do not see the monkeypatched transcriber, hence --no-bleep.
    make_take(episode / "ian.wav")
    make_take(episode / "josh.wav")

    assert prep(episode, "--no-bleep", str(episode / "ian.wav"), str(episode / "josh.wav")) == 0
    assert (episode / "ian_prepped.wav").exists()
    assert (episode / "josh_prepped.wav").exists()


def max_volume_of_head(path: Path, seconds: float) -> float:
    output = ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-t", str(seconds), "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"]
    )
    return float(output.split("max_volume:")[1].split("dB")[0])


def test_a_rig_s_audio_delay_holds_the_audio_back_by_whole_frames(episode):
    (episode.parent / "rigs" / "josh.toml").write_text("audio_delay_frames = 3\n" + RIG)
    make_video(episode / "josh.mp4")  # 15 fps: 3 frames are 0.2 s

    assert prep(episode, "--no-bleep", str(episode / "josh.mp4")) == 0

    out = episode / "josh_prepped.mov"
    assert max_volume_of_head(out, 0.15) < -60
    assert max_volume_of_head(episode / "josh.mp4", 0.15) > -40


def test_a_wav_has_no_picture_to_sync_so_the_delay_is_reported_not_applied(
    episode, capsys
):
    (episode.parent / "rigs" / "josh.toml").write_text("audio_delay_frames = 3\n" + RIG)
    make_take(episode / "josh.wav")

    assert prep(episode, "--no-bleep", str(episode / "josh.wav")) == 0

    assert max_volume_of_head(episode / "josh_prepped.wav", 0.15) > -40
    assert "audio_delay_frames" in capsys.readouterr().err


def test_a_file_not_named_after_a_rig_preps_with_the_rig_given(episode):
    make_take(episode / "intro.wav")

    assert prep(episode, "--no-bleep", str(episode / "intro.wav")) == 1
    assert prep(episode, "--no-bleep", "--rig", "josh", str(episode / "intro.wav")) == 0
    assert (episode / "intro_prepped.wav").exists()


def test_a_stereo_take_leaves_prep_stereo_and_at_delivery_loudness(episode):
    """The bleep used to downmix after the leveling: the same audio in one
    channel meters 3 LU lower, so a stereo take came out at -19 LUFS."""
    make_take(episode / "mono.wav")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(episode / "mono.wav"),
         "-ac", "2", str(episode / "ian.wav")],
        check=True,
    )
    (episode / "mono.wav").unlink()

    assert prep(episode, str(episode / "ian.wav")) == 0

    out = episode / "ian_prepped.wav"
    assert streams_of(out) == ["pcm_s24le,audio"]
    channels = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=channels",
         "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert channels == "2"
    integrated, peak = loudness_of(out)
    assert integrated == pytest.approx(-16.0, abs=0.5)
    assert peak <= -1.0


# Whatever can be known without rendering stops prep before any work starts.
# "floor" is the first thing a take's work prints, so its absence is the proof.


def test_a_misspelled_setting_in_audio_toml_stops_everything_before_any_work(
    episode, capsys
):
    make_take(episode / "ian.wav")
    make_take(episode / "josh.wav")
    (episode / "audio.toml").write_text("[takes.josh.compressor]\nratoi = 4\n")

    assert prep(episode, str(episode / "ian.wav"), str(episode / "josh.wav")) == 1

    err = capsys.readouterr().err
    assert "unknown setting ratoi" in err and "audio.toml" in err
    assert "floor" not in err
    assert not (episode / "ian_prepped.wav").exists()


def test_a_missing_rnnoise_model_stops_everything_before_any_work(episode, capsys):
    make_take(episode / "ian.wav")
    (episode.parent / "rigs" / "ian.toml").write_text(
        RIG + '\n[[stage]]\nname = "rnnoise"\nenabled = true\n'
    )

    assert prep(episode, "--rnnoise-models", str(episode), str(episode / "ian.wav")) == 1

    err = capsys.readouterr().err
    assert "ian.wav: no RNNoise model" in err
    assert "floor" not in err


def test_a_wordlist_with_a_misspelled_key_stops_everything_before_any_work(
    episode, capsys
):
    make_take(episode / "ian.wav")
    (episode / "words.toml").write_text('term = ["fuck"]\n')

    assert prep(episode, "--wordlist", str(episode / "words.toml"),
                str(episode / "ian.wav")) == 1

    err = capsys.readouterr().err
    assert "words.toml: unknown setting term" in err
    assert "floor" not in err


def test_an_audio_delay_on_a_file_with_no_picture_stops_everything_before_any_work(
    episode, capsys
):
    (episode.parent / "rigs" / "josh.toml").write_text("audio_delay_frames = 3\n" + RIG)
    make_take(episode / "josh.wav")
    (episode / "josh.wav").rename(episode / "josh.mka")  # audio, and not a .wav

    assert prep(episode, "--no-bleep", str(episode / "josh.mka")) == 1

    err = capsys.readouterr().err
    assert "josh.mka: audio_delay_frames = 3" in err and "frame rate" in err
    assert "floor" not in err


def frames_of(path: Path) -> int:
    return int(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip())


def comment_of(path: Path) -> str:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags=comment",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def test_a_wav_shorter_than_its_video_costs_the_picture_no_frames(episode):
    """-shortest used to end the file with the audio, and the tail of the
    picture went with it."""
    make_video(episode / "ian.mp4")            # 4 s at 15 fps
    make_take(episode / "ian.wav", seconds=2)  # the take's audio, and shorter

    assert prep(episode, "--no-bleep", str(episode / "ian.mp4")) == 0

    assert frames_of(episode / "ian.mp4") == 60
    assert frames_of(episode / "ian_prepped.mov") == 60


def test_an_audio_delay_that_brings_the_audio_forward_costs_the_picture_no_frames(
    episode,
):
    (episode.parent / "rigs" / "josh.toml").write_text("audio_delay_frames = -3\n" + RIG)
    make_video(episode / "josh.mp4")

    assert prep(episode, "--no-bleep", str(episode / "josh.mp4")) == 0

    assert frames_of(episode / "josh_prepped.mov") == 60


def test_the_prepped_file_says_whether_it_was_bleeped(episode, capsys):
    """A take prepped with --no-bleep has the name and the loudness of a
    censored one; the comment is what tells them apart."""
    make_take(episode / "ian.wav")
    make_video(episode / "josh.mp4")

    assert prep(episode, "-j", "1", str(episode / "ian.wav"), str(episode / "josh.mp4")) == 0
    assert comment_of(episode / "ian_prepped.wav").endswith(": 0 span(s) bleeped")
    assert comment_of(episode / "josh_prepped.mov").endswith(": 0 span(s) bleeped")
    assert "(0 span(s) bleeped)" in capsys.readouterr().err

    assert prep(episode, "--no-bleep", "-j", "1",
                str(episode / "ian.wav"), str(episode / "josh.mp4")) == 0
    assert comment_of(episode / "ian_prepped.wav").endswith(": not bleeped")
    assert comment_of(episode / "josh_prepped.mov").endswith(": not bleeped")
    assert comment_of(episode / "ian_prepped.wav").startswith("podio ")


def test_a_file_that_fails_leaves_the_earlier_output_and_says_it_is_earlier(
    episode, capsys
):
    (episode / "josh.wav").write_bytes(b"not audio")
    (episode / "josh_prepped.wav").write_bytes(b"from an earlier run")

    assert prep(episode, "--no-bleep", str(episode / "josh.wav")) == 1

    assert (episode / "josh_prepped.wav").read_bytes() == b"from an earlier run"
    assert sorted(p.name for p in episode.iterdir()) == ["josh.wav", "josh_prepped.wav"]
    assert "josh_prepped.wav is left from an earlier run" in capsys.readouterr().err


def test_files_at_the_same_time_divide_the_threads_and_one_file_has_them_all():
    assert threads_each(1) == THREADS
    for files in range(1, 40):
        assert threads_each(files) >= 1
        assert files * threads_each(files) <= max(THREADS, files)


def test_the_detection_options_reach_the_transcriber_and_the_spans(
    episode, monkeypatch, capsys
):
    heard = {}

    class Recording:
        def __init__(self, **options):
            heard.update(options)

        def transcribe(self, _audio_path):
            # 0.4 confidence: under --min-confidence 0.5, so nothing is bleeped.
            return [Word(text="fuck", start=1.0, end=1.5, confidence=0.4)]

    monkeypatch.setattr("podio.prep.WhisperXTranscriber", Recording)
    make_take(episode / "ian.wav")

    assert prep(episode, str(episode / "ian.wav"), "--asr-device", "cuda",
                "--language", "nl", "--min-confidence", "0.5") == 0
    assert heard == {"model_size": "base.en", "device": "cuda", "language": "nl",
                     "threads": THREADS}
    assert "detected 0 span(s)" in capsys.readouterr().err
