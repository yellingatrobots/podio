from pathlib import Path

import pytest

from podio.ffmpeg import (
    FFMPEG_VARIABLE,
    analyse_command,
    encode_video_command,
    executable,
    level_command,
    measure_command,
    parse_frame_rate,
    parse_has_picture,
    parse_loudness,
    parse_noise_floor,
    parse_window_levels,
    parse_window_samples,
    play,
    player,
    render_command,
    speech_levels_command,
    tag_command,
    whole,
)


def test_executable_is_whatever_is_on_the_path_by_default():
    assert executable() == "ffmpeg"


def test_executable_prefers_the_one_the_package_baked_in(tmp_path, monkeypatch):
    """The installed entry point runs from episode directories, where the
    ambient ffmpeg is whatever the machine has rather than the pinned one."""
    baked = tmp_path / "ffmpeg"
    baked.write_text("#!/bin/sh\n")
    baked.chmod(0o755)
    monkeypatch.setenv(FFMPEG_VARIABLE, str(baked))
    assert executable() == str(baked)


def test_executable_falls_back_when_the_baked_path_has_gone(tmp_path, monkeypatch):
    """A nix store path moves when the flake is updated, and a stale install
    should still be able to clean an episode."""
    monkeypatch.setenv(FFMPEG_VARIABLE, str(tmp_path / "vanished" / "ffmpeg"))
    assert executable() == "ffmpeg"


def test_falling_back_says_so_once(tmp_path, monkeypatch, capsys):
    """The fallback runs a different ffmpeg from the one podio was tested
    against; that is said, not hidden, and said once, not per command."""
    gone = tmp_path / "gone" / "ffmpeg"
    monkeypatch.setenv(FFMPEG_VARIABLE, str(gone))
    executable()
    executable()
    err = capsys.readouterr().err
    assert err.count(str(gone)) == 1
    assert FFMPEG_VARIABLE in err


def test_commands_run_the_resolved_executable(tmp_path, monkeypatch):
    baked = tmp_path / "ffmpeg"
    baked.write_text("#!/bin/sh\n")
    baked.chmod(0o755)
    monkeypatch.setenv(FFMPEG_VARIABLE, str(baked))
    assert analyse_command(Path("ian.wav"))[0] == str(baked)

def windows(*levels: str) -> str:
    return "".join(
        f"frame:{i}\nlavfi.astats.Overall.RMS_level={v}\n"
        for i, v in enumerate(levels)
    )


#: Twenty windows, so that the 5th percentile is the second quietest: not the
#: quietest, and not the third, where the 10th percentile is.
QUIET_TO_LOUD = windows(
    "-70.0", "-69.0", "-68.0", "-60.0", "-50.0",
    "-40.0", "-30.0", "-20.0", "-15.0", "-10.0",
    "-10.0", "-10.0", "-10.0", "-10.0", "-10.0",
    "-10.0", "-10.0", "-10.0", "-10.0", "-10.0",
)

EBUR128_OUTPUT = """
[Parsed_ebur128_0 @ 0x11] t: 1.4 M: -30.0 S: -120.7 I: -99.9 LUFS LRA: 0.0 LU
[Parsed_ebur128_0 @ 0x11] t: 2.4 M: -28.0 S: -120.7 I: -28.1 LUFS LRA: 0.0 LU
[Parsed_ebur128_0 @ 0x11] Summary:

  Integrated loudness:
    I:         -24.0 LUFS
    Threshold: -39.0 LUFS

  Loudness range:
    LRA:        19.9 LU
    Threshold: -48.9 LUFS

  True peak:
    Peak:       -4.0 dBFS
"""


def test_noise_floor_is_a_low_percentile_of_the_windows():
    assert parse_noise_floor(QUIET_TO_LOUD) == pytest.approx(-69.0)


def test_noise_floor_ignores_digitally_silent_windows():
    with_silence = windows("-inf", "-inf") + QUIET_TO_LOUD
    assert parse_noise_floor(with_silence) == pytest.approx(-69.0)


def test_noise_floor_ignores_windows_below_the_sanity_limit():
    with_near_silence = windows("-120.0", "-115.0") + QUIET_TO_LOUD
    assert parse_noise_floor(with_near_silence) == pytest.approx(-69.0)


def test_noise_floor_complains_when_nothing_is_measurable():
    with pytest.raises(ValueError, match="noise floor"):
        parse_noise_floor(windows("-inf", "-inf"))


def test_parse_loudness_reads_the_summary_not_the_running_frames():
    integrated, peak = parse_loudness(EBUR128_OUTPUT)
    assert integrated == pytest.approx(-24.0)
    assert peak == pytest.approx(-4.0)


def test_parse_loudness_complains_when_absent():
    with pytest.raises(ValueError, match="loudness"):
        parse_loudness("nothing useful here")


def test_analyse_command_measures_in_100_ms_windows_at_the_working_rate():
    """Resampling first is what makes a window exactly 100 ms wide whatever
    rate the take arrived at — a short window shifts the noise-floor percentile."""
    cmd = analyse_command(Path("ian.wav"))
    assert cmd[-3:] == ["-f", "null", "-"]
    assert cmd[cmd.index("-af") + 1] == (
        "aresample=48000,asetnsamples=n=4800,astats=metadata=1:reset=1,"
        "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-"
    )


def test_speech_levels_are_measured_in_10_ms_windows_at_the_working_rate():
    cmd = speech_levels_command(Path("intro.wav"), voice_band=False)
    assert cmd[-3:] == ["-f", "null", "-"]
    assert cmd[cmd.index("-map") + 1] == "0:a:0"
    assert cmd[cmd.index("-af") + 1] == (
        "aresample=48000,asetnsamples=n=480:p=0,"
        "astats=metadata=1:reset=1:measure_perchannel=none"
        ":measure_overall=RMS_level+Number_of_samples,"
        "ametadata=print:file=-"
    )


def test_the_voice_band_is_cut_out_before_the_windows_are_measured():
    """After the resample, so both reports of a file have the same windows."""
    cmd = speech_levels_command(Path("intro.wav"), voice_band=True)
    assert cmd[cmd.index("-af") + 1].startswith(
        "aresample=48000,highpass=f=100,lowpass=f=1000,asetnsamples=n=480:p=0,"
    )


def test_window_levels_are_read_in_order_with_silence_as_minus_infinity():
    assert parse_window_levels(windows("-20.5", "-inf", "-61.0")) == [
        -20.5, float("-inf"), -61.0,
    ]


def test_the_samples_of_the_windows_add_up_to_the_length_that_was_read():
    """As ffmpeg 9 prints two windows, the last of them a short one."""
    output = (
        "frame:99   pts:47520   pts_time:0.99\n"
        "lavfi.astats.Overall.RMS_level=-21.073744\n"
        "lavfi.astats.Overall.Number_of_samples=480.000000\n"
        "frame:100  pts:48000   pts_time:1\n"
        "lavfi.astats.Overall.RMS_level=-inf\n"
        "lavfi.astats.Overall.Number_of_samples=240.000000\n"
    )

    assert parse_window_samples(output) == 720
    assert parse_window_levels(output) == [-21.073744, float("-inf")]
    assert parse_window_samples("") == 0


def test_analysis_decodes_the_first_audio_stream_and_never_the_picture():
    """With no map, ffmpeg gives the null muxer the video too and decodes all
    of it; with one, the stream analysed is the stream every later pass reads."""
    cmd = analyse_command(Path("ian.mp4"))
    assert cmd[cmd.index("-map") + 1] == "0:a:0"
    assert cmd.count("-map") == 1


def test_the_stream_that_is_rendered_is_the_stream_that_is_measured():
    for cmd in (
        render_command(Path("ep.mov"), "highpass=f=80", Path("tmp.wav")),
        measure_command(Path("ep.mov")),
        level_command(Path("ep.mov"), 8.0, Path("out.wav")),
    ):
        assert cmd[cmd.index("-map") + 1] == "0:a:0"
        assert cmd.count("-map") == 1


def test_render_command_pins_the_working_rate_ahead_of_the_chain():
    cmd = render_command(Path("ian.wav"), "highpass=f=80", Path("tmp.wav"))
    chain = cmd[cmd.index("-af") + 1]
    assert chain == "aresample=48000,highpass=f=80,ebur128=peak=true"
    assert cmd[cmd.index("-c:a") + 1] == "pcm_f32le"
    assert cmd[-1] == "tmp.wav"


def test_render_command_survives_a_chain_with_no_stages_enabled():
    cmd = render_command(Path("ian.wav"), "", Path("tmp.wav"))
    assert cmd[cmd.index("-af") + 1] == "aresample=48000,ebur128=peak=true"


def test_measuring_meters_only_the_first_audio_stream():
    cmd = measure_command(Path("ep.mp4"))
    assert cmd[cmd.index("-map") + 1] == "0:a:0"
    assert cmd[cmd.index("-af") + 1] == "ebur128=peak=true"
    assert cmd[-3:] == ["-f", "null", "-"]


def test_leveling_limits_oversampled_and_leaves_the_level_alone():
    cmd = level_command(Path("ep.mp4"), 8.0, Path("master.wav"))
    chain = cmd[cmd.index("-af") + 1].split(",")

    assert chain[0] == "volume=8dB"
    assert chain[1] == "aresample=192000"
    assert chain[2].startswith("alimiter=")
    # alimiter re-normalises unless told not to, and its look-ahead would
    # shift the audio against the picture unless compensated.
    assert "level=false" in chain[2] and "latency=true" in chain[2]
    assert chain[3] == "aresample=48000"
    # Metered as it renders, so a pass that misses the target is known at once.
    assert chain[4] == "ebur128=peak=true"
    assert cmd[cmd.index("-c:a") + 1] == "pcm_s24le"
    assert cmd[-1] == "master.wav"


def test_the_mastered_video_copies_the_picture_and_encodes_aac():
    cmd = encode_video_command(Path("ep.mov"), Path("master.wav"), Path("out.mp4"))
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert cmd[cmd.index("-b:a") + 1] == "192k"
    assert "+faststart" in cmd
    assert cmd[-1] == "out.mp4"


def test_the_prepped_video_copies_the_picture_and_keeps_the_audio_pcm():
    cmd = encode_video_command(Path("ep.mp4"), Path("a.wav"), Path("out.mov"))
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-c:a") + 1] == "pcm_s24le"
    assert "-b:a" not in cmd


STREAMS = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'josh.mp4':
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(progressive), 1920x1080 [SAR 1:1 DAR 16:9], 8012 kb/s, 29.97 fps, 29.97 tbr, 30k tbn (default)
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 128 kb/s (default)
"""


def test_the_frame_rate_is_read_from_the_video_stream():
    assert parse_frame_rate(STREAMS) == pytest.approx(29.97)


def test_a_file_with_no_video_stream_has_no_frame_rate():
    audio_only = "\n".join(
        line for line in STREAMS.splitlines() if "Video" not in line
    )
    with pytest.raises(ValueError, match="frame rate"):
        parse_frame_rate(audio_only)


def test_a_video_stream_is_a_picture_and_cover_art_is_not():
    cover = STREAMS.replace("30k tbn (default)", "90k tbn (attached pic)")
    audio_only = "\n".join(
        line for line in STREAMS.splitlines() if "Video" not in line
    )

    assert parse_has_picture(STREAMS)
    assert not parse_has_picture(cover)
    assert not parse_has_picture(audio_only)


def test_audio_over_a_picture_is_padded_so_the_picture_is_the_shortest_stream():
    """-shortest ends the file with its shortest stream: unpadded, audio that
    ends first takes the tail of the picture with it."""
    cmd = encode_video_command(Path("ep.mp4"), Path("a.wav"), Path("out.mov"), pad=True)
    assert _audio_filter(cmd) == "apad"
    assert "-shortest" in cmd


def test_the_pad_comes_after_the_delay_so_the_delay_is_not_padded_away():
    held = encode_video_command(
        Path("ep.mp4"), Path("a.wav"), Path("out.mov"), 0.1, pad=True
    )
    cut = encode_video_command(
        Path("ep.mp4"), Path("a.wav"), Path("out.mov"), -0.1, pad=True
    )
    assert _audio_filter(held) == "adelay=delays=100:all=1,apad"
    assert _audio_filter(cut) == "atrim=start=0.1,asetpts=PTS-STARTPTS,apad"


def test_a_comment_is_written_over_the_source_s_metadata():
    cmd = encode_video_command(
        Path("ep.mp4"), Path("a.wav"), Path("out.mov"), comment="podio 1: not bleeped"
    )
    assert cmd[cmd.index("-metadata") + 1] == "comment=podio 1: not bleeped"
    assert cmd.index("-metadata") > cmd.index("-map_metadata")
    plain = encode_video_command(Path("ep.mp4"), Path("a.wav"), Path("out.mov"))
    assert "-metadata" not in plain


def test_tagging_copies_the_audio_and_never_encodes_it():
    cmd = tag_command(Path("a.wav"), Path("out.wav"), "podio 1: not bleeped")
    assert cmd[cmd.index("-c:a") + 1] == "copy"
    assert cmd[cmd.index("-metadata") + 1] == "comment=podio 1: not bleeped"
    assert cmd[-1] == "out.wav"


# A file under its final name is a result. One that failed part-way is not.


def test_a_file_is_under_its_name_only_once_it_is_whole(tmp_path):
    destination = tmp_path / "ian_prepped.mov"
    with whole(destination) as written:
        assert written.parent == destination.parent
        assert written.suffix == ".mov"  # the suffix picks ffmpeg's container
        assert written.name.startswith(".")
        written.write_text("new")
        assert not destination.exists()
    assert destination.read_text() == "new"
    assert [p.name for p in tmp_path.iterdir()] == ["ian_prepped.mov"]


def test_a_write_that_fails_leaves_the_earlier_file_and_no_part_of_a_new_one(tmp_path):
    destination = tmp_path / "ian_prepped.mov"
    destination.write_text("earlier")
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        with whole(destination) as written:
            written.write_text("half")
            raise RuntimeError("ffmpeg failed")
    assert destination.read_text() == "earlier"
    assert [p.name for p in tmp_path.iterdir()] == ["ian_prepped.mov"]


def _audio_filter(cmd):
    return cmd[cmd.index("-af") + 1] if "-af" in cmd else None


def test_the_prepped_video_leaves_the_audio_where_it_is_by_default():
    cmd = encode_video_command(Path("ep.mp4"), Path("a.wav"), Path("out.mp4"))
    assert _audio_filter(cmd) is None


def test_a_positive_delay_holds_the_audio_back_with_silence():
    cmd = encode_video_command(
        Path("ep.mp4"), Path("a.wav"), Path("out.mp4"), audio_delay_s=0.1335
    )
    assert _audio_filter(cmd) == "adelay=delays=133.5:all=1"


def test_a_negative_delay_cuts_the_head_of_the_audio():
    cmd = encode_video_command(
        Path("ep.mp4"), Path("a.wav"), Path("out.mp4"), audio_delay_s=-0.1
    )
    assert _audio_filter(cmd) == "atrim=start=0.1,asetpts=PTS-STARTPTS"


def stand_in(directory: Path, name: str, script: str = "") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return path


def test_with_none_beside_its_ffmpeg_the_player_is_the_ffplay_on_the_path(
    tmp_path, monkeypatch
):
    baked = stand_in(tmp_path / "baked", "ffmpeg")
    on_path = stand_in(tmp_path / "path", "ffplay")
    monkeypatch.setenv(FFMPEG_VARIABLE, str(baked))
    monkeypatch.setenv("PATH", str(tmp_path / "path"))

    assert player() == str(on_path)


def test_each_file_is_played_to_its_end_with_no_window(tmp_path, played):
    play([tmp_path / "first.wav", tmp_path / "second.wav"])

    assert played.read_text().splitlines() == [
        f"-nodisp -autoexit -loglevel error {tmp_path / 'first.wav'}",
        f"-nodisp -autoexit -loglevel error {tmp_path / 'second.wav'}",
    ]


def test_with_no_player_the_error_names_the_files_to_play(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv(FFMPEG_VARIABLE, raising=False)

    with pytest.raises(RuntimeError, match=r"^no ffplay to play with.*: a\.wav, b\.wav$"):
        play([Path("a.wav"), Path("b.wav")])


def test_a_player_that_fails_is_an_error_with_what_it_said(tmp_path, monkeypatch):
    stand_in(tmp_path, "ffplay", "echo no audio device >&2; exit 1")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv(FFMPEG_VARIABLE, raising=False)

    with pytest.raises(
        RuntimeError, match=r"^ffplay could not play a\.wav: no audio device$"
    ):
        play([Path("a.wav")])
