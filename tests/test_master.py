"""`podio master`: the NLE's export in, the file to publish out."""

import shutil
import subprocess
from pathlib import Path

import pytest

from podio import ffmpeg
from podio.cli import main
from podio.master import bus_chain, output_path

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)


def make_export(path: Path, seconds: int = 12):
    """What an NLE exports: a picture over a quiet stereo mix, as PCM.

    The mix is a tone that is 18 dB louder in its second half, with pink
    noise under it, so both the compressor and the limiter have work to do.
    """
    half = seconds / 2
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size=160x120:rate=15:d={seconds}",
            "-f", "lavfi", "-i", f"sine=f=440:d={seconds}:sample_rate=48000",
            "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=pink:a=0.01:r=48000",
            "-filter_complex",
            f"[1:a]volume='if(lt(t,{half}),0.0158,0.126)':eval=frame[tone];"
            "[tone][2:a]amix=inputs=2:normalize=0,pan=stereo|c0=c0|c1=c0[out]",
            "-map", "0:v", "-map", "[out]",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "pcm_s24le", str(path),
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
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,channels", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.split()


@pytest.fixture
def export(tmp_path):
    make_export(tmp_path / "episode.mov")
    return tmp_path / "episode.mov"


def test_the_master_is_an_mp4_at_delivery_loudness_with_the_picture_copied(export):
    assert loudness_of(export)[0] < -24.0

    assert main(["master", str(export)]) == 0

    out = export.with_name("episode_mastered.mp4")
    assert streams_of(out) == ["mpeg4,video", "aac,audio,2"]
    integrated, peak = loudness_of(out)
    assert integrated == pytest.approx(-16.0, abs=1.0)
    assert peak <= -1.0
    assert sorted(p.name for p in export.parent.iterdir()) == [
        "episode.mov", "episode_mastered.mp4",
    ]


def test_the_master_is_as_long_as_the_export(export):
    def duration(path: Path) -> float:
        return float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout)

    assert main(["master", str(export)]) == 0
    mastered = duration(export.with_name("episode_mastered.mp4"))
    assert mastered == pytest.approx(duration(export), abs=0.1)


def test_no_compress_still_lands_on_delivery_loudness(export, tmp_path):
    out = tmp_path / "plain.mp4"

    assert main(["master", "--no-compress", "--out", str(out), str(export)]) == 0

    integrated, peak = loudness_of(out)
    assert integrated == pytest.approx(-16.0, abs=1.0)
    assert peak <= -1.0


def test_the_bus_compressor_narrows_the_gap_between_loud_and_quiet(export, tmp_path):
    def quiet_half_rms(path: Path) -> float:
        output = ffmpeg.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-t", "5", "-i", str(path),
             "-af", "volumedetect", "-f", "null", "-"]
        )
        return float(output.split("mean_volume:")[1].split("dB")[0])

    compressed, plain = tmp_path / "compressed.mp4", tmp_path / "plain.mp4"
    assert main(["master", "--out", str(compressed), str(export)]) == 0
    assert main(["master", "--no-compress", "--out", str(plain), str(export)]) == 0

    # Both land on the same integrated loudness, which the loud half sets, so
    # a narrower range shows as a louder quiet half.
    assert quiet_half_rms(compressed) > quiet_half_rms(plain) + 1.0


def test_the_bus_chain_gains_to_delivery_loudness_before_it_compresses():
    gain, compressor = bus_chain(-24.0, compress=True).split(",")
    assert gain == "volume=8dB"
    assert compressor.startswith("acompressor=threshold=-18dB:ratio=2:")
    assert bus_chain(-12.5, compress=False) == "volume=-3.5dB"


def test_the_master_is_named_after_the_export_and_is_always_an_mp4():
    assert output_path(Path("ep/episode.mov")) == Path("ep/episode_mastered.mp4")
    assert output_path(Path("episode.mp4")) == Path("episode_mastered.mp4")


def test_a_missing_export_is_an_error_and_writes_nothing(tmp_path):
    assert main(["master", str(tmp_path / "episode.mov")]) == 1
    assert list(tmp_path.iterdir()) == []


def test_the_master_cannot_be_written_over_the_export(export):
    before = export.read_bytes()
    assert main(["master", "--out", str(export), str(export)]) == 1
    assert export.read_bytes() == before


def test_a_file_that_is_not_media_is_an_error(tmp_path):
    (tmp_path / "episode.mov").write_bytes(b"not a video")
    assert main(["master", str(tmp_path / "episode.mov")]) == 1
    assert not (tmp_path / "episode_mastered.mp4").exists()
