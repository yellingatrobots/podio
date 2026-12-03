"""The debug steps, run against the real ffmpeg."""

import shutil
import subprocess
from pathlib import Path

import pytest

from podio import ffmpeg
from podio.cli import main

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
