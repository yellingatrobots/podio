import math
import shutil
import subprocess

import pytest

from podio import ffmpeg
from podio.bleep import bleep_chunks, bleep_pcm, render_file
from podio.ffmpeg import (
    decode_command,
    mux_command,
    mux_pcm_command,
    write_pcm_command,
)


def test_mux_command_muxes_censored_audio_over_source_video():
    cmd = mux_command("in.mp4", "/tmp/censored.wav", "out.mp4")

    assert cmd == [
        "ffmpeg", "-y",
        "-i", "in.mp4",          # input 0: the original (video kept)
        "-i", "/tmp/censored.wav",  # input 1: the bleeped audio
        "-map", "0:v?",          # copy any video stream(s) from the source
        "-map", "1:a",           # take audio only from the censored track
        "-c:v", "copy",          # never re-encode the video
        "-c:a", "aac",           # encode the replacement audio
        "-shortest",
        "out.mp4",
    ]


def test_mux_into_a_mov_copies_the_audio_rather_than_encoding_it():
    cmd = mux_command("in.mp4", "/tmp/censored.wav", "out.mov")

    assert cmd[cmd.index("-c:a") + 1] == "copy"


def test_bleep_replaces_samples_inside_span_and_leaves_the_rest():
    sr = 8000
    samples = [5] * sr  # 1s of a constant non-zero background
    out = bleep_pcm(samples, sr, [(0.25, 0.75)], freq=1000, amplitude=10000)

    assert len(out) == sr
    assert list(out[:2000]) == [5] * 2000        # before the span: untouched
    assert list(out[6000:]) == [5] * 2000        # after the span: untouched
    assert any(s != 5 for s in out[2000:6000])   # inside: a tone was written


def test_tone_is_a_1khz_sine_at_the_given_amplitude():
    sr = 8000
    # No fade: this is the shape of the tone itself, not of its edges.
    out = bleep_pcm(
        [0] * sr, sr, [(0.25, 0.75)], freq=1000, amplitude=10000, fade_seconds=0
    )

    # Span starts at sample 2000. Phase restarts there, so the onset is 0 and a
    # quarter-period later (2 samples, since 1kHz @ 8kHz = 8 samples/cycle) the
    # sine peaks at +amplitude.
    assert out[2000] == 0
    assert out[2002] == 10000
    assert max(out) == 10000
    assert min(out) == -10000


def test_samples_are_carried_at_32_bit_so_24_bit_audio_survives():
    """A 24-bit take does not fit in the int16 array the splice used to use."""
    sr = 8000
    loud = 8_000_000  # beyond int16, well inside 24-bit
    out = bleep_pcm([loud] * sr, sr, [], freq=1000, amplitude=1000)

    assert out.typecode == "i"
    assert out.itemsize == 4
    assert list(out[:3]) == [loud, loud, loud]


def test_the_tone_clamps_to_the_32_bit_range_not_the_16_bit_one():
    sr = 8000
    huge = 3_000_000_000  # past int32; must clamp, not wrap
    out = bleep_pcm([0] * sr, sr, [(0.0, 1.0)], freq=1000, amplitude=huge)

    assert max(out) == 2_147_483_647
    assert min(out) == -2_147_483_648


def test_the_take_crosses_over_to_the_tone_at_each_edge_of_a_span():
    """A hard cut from speech to tone is a step, and a step is a click."""
    sr = 8000
    level = 1_000_000
    out = bleep_pcm(
        [level] * sr, sr, [(0.25, 0.75)], freq=1000, amplitude=10000,
        fade_seconds=0.005,  # 40 frames at 8 kHz
    )

    # The span's own first and last frames are still the take, untouched.
    assert out[2000] == level
    assert out[5999] == level
    # Halfway through each fade the take is at half level under the tone.
    assert out[2020] == pytest.approx(level / 2, abs=10000)
    assert out[5979] == pytest.approx(level / 2, abs=10000)
    # Past the fade nothing of the take is left.
    assert max(abs(s) for s in out[2040:5960]) == 10000
    # No frame steps by more than the fade's slope plus the tone's own.
    steps = [abs(b - a) for a, b in zip(out[1990:2050], out[1991:2051])]
    assert max(steps) < level / 40 + 2 * 10000


def test_a_fade_never_takes_more_than_half_of_a_short_span():
    sr = 8000
    out = bleep_pcm(
        [0] * sr, sr, [(0.5, 0.5025)], freq=1000, amplitude=10000, fade_seconds=1.0
    )  # 20 frames: 10 in, 10 out

    assert out[4000] == 0 and out[4019] == 0
    assert any(s != 0 for s in out[4000:4020])
    assert list(out[4020:]) == [0] * (sr - 4020)


def test_every_channel_of_a_frame_gets_the_tone_and_no_other_frame_does():
    sr = 8000
    left, right = 5, -7
    interleaved = [left, right] * sr  # one second of stereo
    out = bleep_pcm(
        interleaved, sr, [(0.25, 0.75)], freq=1000, amplitude=10000,
        channels=2, fade_seconds=0,
    )

    assert len(out) == 2 * sr
    assert list(out[:4000]) == [left, right] * 2000   # frames 0..1999
    assert list(out[12000:]) == [left, right] * 2000  # frames 6000..
    assert list(out[4000:12000:2]) == list(out[4001:12000:2])  # left == right
    assert out[4004] == 10000 and out[4005] == 10000  # frame 2002: the peak


def test_a_take_bleeped_in_chunks_is_the_take_bleeped_whole():
    """Property, over seeded random takes, spans and chunk sizes: where the
    chunks fall changes nothing, not the phase of the tone nor its fades."""
    import random
    from array import array

    rng = random.Random(20261203)
    for _ in range(60):
        channels = rng.choice([1, 2])
        rate = rng.choice([100, 441, 1000])
        frames = rng.randrange(1, 900)
        samples = [rng.randrange(-(2**23), 2**23) for _ in range(frames * channels)]
        spans = []
        for _ in range(rng.randrange(0, 5)):
            start = rng.uniform(-0.5, frames / rate)
            spans.append((start, start + rng.uniform(0, 3)))
        options = dict(freq=37.0, amplitude=rng.randrange(1, 2**31),
                       channels=channels, fade_seconds=rng.choice([0, 0.005, 0.2]))

        whole = bleep_pcm(samples, rate, spans, **options)

        raw = array("i", samples).tobytes()
        frame_bytes = 4 * channels
        cuts = sorted(rng.sample(range(1, frames), min(frames - 1, rng.randrange(0, 6))))
        edges = [0, *(c * frame_bytes for c in cuts), len(raw)]
        chunks = [raw[a:b] for a, b in zip(edges, edges[1:])]
        chunked = b"".join(bleep_chunks(chunks, rate, spans, **options))

        assert chunked == whole.tobytes()


def test_a_chunk_no_span_touches_is_passed_on_as_it_came():
    chunk = bytes(8 * 100)
    (out,) = bleep_chunks([chunk], 100, [(5.0, 6.0)], channels=2)
    assert out is chunk


def test_decode_asks_ffmpeg_for_32_bit_samples_with_the_channels_kept():
    cmd = decode_command("in.wav")
    assert cmd[cmd.index("-c:a") + 1] == "pcm_s32le"
    assert cmd[cmd.index("-f") + 1] == "s32le"
    assert cmd[cmd.index("-map") + 1] == "0:a:0"
    # No downmix: a take leveled in stereo and written in mono loses 3 LU.
    assert "-ac" not in cmd
    assert cmd[-1] == "-"


def test_a_wav_render_reads_the_splice_on_stdin_and_writes_24_bit():
    cmd = write_pcm_command(48000, "out.wav", channels=1)

    assert cmd[cmd.index("-f") + 1] == "s32le"
    assert cmd[cmd.index("-ar") + 1] == "48000"
    assert cmd[cmd.index("-ac") + 1] == "1"
    assert cmd[cmd.index("-i") + 1] == "-"
    assert cmd[cmd.index("-c:a") + 1] == "pcm_s24le"
    assert cmd[-1] == "out.wav"


def test_a_muxed_render_reads_the_splice_on_stdin():
    cmd = mux_pcm_command("in.mov", 44100, "out.mov", channels=2)

    assert cmd[cmd.index("-i") + 1] == "in.mov"      # input 0: the source
    assert cmd[cmd.index("-ar") + 1] == "44100"      # input 1: the splice
    assert cmd[cmd.index("-ac") + 1] == "2"
    assert cmd[cmd.index("-c:a") + 1] == "pcm_s24le"
    assert cmd[-1] == "out.mov"


def test_a_muxed_render_encodes_where_the_container_cannot_carry_pcm():
    cmd = mux_pcm_command("in.mp4", 48000, "out.mp4", channels=1)

    assert cmd[cmd.index("-c:a") + 1] == "aac"


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)


def take_24_bit(path, *, rate: int = 48000, channels: int = 1):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", f"sine=frequency=200:duration=1:sample_rate={rate}",
         "-ac", str(channels), "-c:a", "pcm_s24le", str(path)],
        check=True,
    )
    return path


def probe(path) -> str:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_name,sample_rate,channels", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def one_span(path):
    path.write_text('{"spans": [{"start": 0.2, "end": 0.4}]}')
    return path


@needs_ffmpeg
def test_rendering_a_24_bit_take_keeps_its_depth(tmp_path):
    source = take_24_bit(tmp_path / "take.wav")
    out = tmp_path / "censored.wav"

    render_file(source, one_span(tmp_path / "m.json"), out)

    assert probe(out) == "pcm_s24le,48000,1"


@needs_ffmpeg
def test_muxing_writes_24_bit_rather_than_the_32_bit_splice(tmp_path):
    """The low 8 bits of the splice are zero; carrying them costs a third more."""
    source = take_24_bit(tmp_path / "take.wav")
    out = tmp_path / "censored.mov"

    render_file(source, one_span(tmp_path / "m.json"), out)

    assert probe(out) == "pcm_s24le,48000,1"


def loudness_of(path) -> float:
    return ffmpeg.parse_loudness(ffmpeg.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"]
    ))[0]


@needs_ffmpeg
def test_a_stereo_take_stays_stereo_and_keeps_its_loudness(tmp_path):
    """Downmixed, the same take meters 3 LU lower: leveled in stereo and
    written in mono, a bleeped take used to leave prep at -19 LUFS."""
    source = take_24_bit(tmp_path / "take.wav", channels=2)
    (tmp_path / "m.json").write_text('{"spans": []}')
    out = tmp_path / "censored.wav"

    render_file(source, tmp_path / "m.json", out)

    assert probe(out) == "pcm_s24le,48000,2"
    assert loudness_of(out) == pytest.approx(loudness_of(source), abs=0.1)


@needs_ffmpeg
def test_outside_the_spans_the_rendered_take_is_the_take_sample_for_sample(tmp_path):
    def samples(path):
        return b"".join(ffmpeg.decode_chunks(path, frame_bytes=8))

    source = take_24_bit(tmp_path / "take.wav", channels=2)
    out = tmp_path / "censored.wav"

    render_file(source, one_span(tmp_path / "m.json"), out)

    before, after = samples(source), samples(out)
    first, end = round(0.2 * 48000) * 8, round(0.4 * 48000) * 8
    assert len(after) == len(before) == 48000 * 8
    assert after[:first] == before[:first]
    assert after[end:] == before[end:]
    assert after[first:end] != before[first:end]


@needs_ffmpeg
def test_a_take_longer_than_one_chunk_arrives_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "SPLICE_CHUNK_FRAMES", 1000)
    source = take_24_bit(tmp_path / "take.wav")
    chunks = list(ffmpeg.decode_chunks(source, frame_bytes=4))

    assert len(chunks) == 48
    assert sum(len(c) for c in chunks) == 48000 * 4


@needs_ffmpeg
def test_a_file_ffmpeg_cannot_decode_fails_the_render_and_names_ffmpeg(tmp_path):
    (tmp_path / "take.wav").write_bytes(b"not audio")
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        list(ffmpeg.decode_chunks(tmp_path / "take.wav", frame_bytes=4))
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        render_file(tmp_path / "take.wav", one_span(tmp_path / "m.json"),
                    tmp_path / "out.wav")


@needs_ffmpeg
def test_an_encoder_that_fails_is_reported_with_what_it_said(tmp_path):
    bad = ["ffmpeg", "-v", "error", "-f", "s32le", "-ar", "48000", "-ac", "1",
           "-i", "-", str(tmp_path / "no_such_directory" / "out.wav")]
    with pytest.raises(RuntimeError, match="no_such_directory"):
        ffmpeg.feed(bad, [bytes(4000)] * 3)
