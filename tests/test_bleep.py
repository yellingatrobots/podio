"""Real, lossless debug bleep renders; the pure splice is tested in Blood."""

import subprocess

import pytest

from blood.judge.blackbox import main
from blood.judge.probes import measure


def take_24_bit(path, channels=1, seconds=1):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=200:duration={seconds}:sample_rate=48000",
                    "-ac", str(channels), "-c:a", "pcm_s24le", path], check=True)
    return path


def samples(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-f", "s32le", "-"])


def render(source, dest, spans='[{"start": 0.2, "end": 0.4}]'):
    edits = source.parent / "m.json"
    edits.write_text('{"spans": ' + spans + '}')
    return main(["debug", "bleep", str(source), str(edits), "--out", str(dest)])


def shape(path):
    return subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels",
                                    "-of", "csv=p=0", path], text=True).strip()


@pytest.mark.parametrize("suffix", ["wav", "mov"])
def test_rendering_a_24_bit_take_keeps_its_depth(tmp_path, suffix):
    source = take_24_bit(tmp_path / "take.wav")
    out = tmp_path / f"censored.{suffix}"
    assert render(source, out) == 0
    assert shape(out) == "pcm_s24le,48000,1"
    assert len(samples(out)) == 48000 * 4


def test_a_stereo_take_stays_stereo_and_keeps_its_loudness(tmp_path):
    source = take_24_bit(tmp_path / "take.wav", channels=2)
    out = tmp_path / "censored.wav"
    assert render(source, out, "[]") == 0
    assert shape(out) == "pcm_s24le,48000,2"
    assert measure(out).integrated_lufs == pytest.approx(measure(source).integrated_lufs, abs=0.1)
    assert samples(out) == samples(source)


def test_outside_the_spans_the_rendered_take_is_the_take_sample_for_sample(tmp_path):
    source = take_24_bit(tmp_path / "take.wav", channels=2)
    out = tmp_path / "censored.wav"
    assert render(source, out) == 0
    before, after = samples(source), samples(out)
    first, end = round(0.2 * 48000) * 8, round(0.4 * 48000) * 8
    assert len(after) == len(before) == 48000 * 8
    assert after[:first] == before[:first]
    assert after[end:] == before[end:]
    assert after[first:end] != before[first:end]


def test_a_take_larger_than_one_pipe_buffer_arrives_whole(tmp_path):
    source = take_24_bit(tmp_path / "take.wav", channels=2, seconds=8)
    out = tmp_path / "out.wav"
    assert render(source, out, "[]") == 0
    assert len(samples(out)) == 8 * 48000 * 2 * 4
    assert samples(out) == samples(source)


def test_a_file_ffmpeg_cannot_decode_fails_the_render_and_names_ffmpeg(tmp_path, capsys):
    source = tmp_path / "take.wav"
    source.write_bytes(b"not audio")
    assert render(source, tmp_path / "out.wav") == 1
    assert "ffmpeg failed" in capsys.readouterr().err
    assert not (tmp_path / "out.wav").exists()


def test_an_encoder_that_fails_is_reported_with_what_it_said(tmp_path, capsys):
    source = take_24_bit(tmp_path / "take.wav")
    assert render(source, tmp_path / "no_such_directory/out.wav") == 1
    assert "no_such_directory" in capsys.readouterr().err
