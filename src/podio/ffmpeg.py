"""Building ffmpeg command lines and reading what ffmpeg says back.

Cleaning is three passes. The middle one is the only expensive one: ebur128
meters while passing audio through, so the chain runs once rather than twice.
"""

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .levels import LIMITER_CEILING_DB, db_to_linear

#: Where the installed package's wrapper records the flake's own ffmpeg.
FFMPEG_VARIABLE = "PODIO_FFMPEG"

WINDOW_RMS = re.compile(r"lavfi\.astats\.Overall\.RMS_level=(-?[\d.]+|-inf)")
#: astats counts the samples of one channel, and prints the count as a float.
WINDOW_SAMPLES = re.compile(r"lavfi\.astats\.Overall\.Number_of_samples=(\d+)")

#: The rate the chain runs at, and so the rate every cleaned take is written at.
#: 48 kHz because that is what video work expects and the only rate `rnnoise`
#: can run at. Every take is brought to it before the chain, once.
WORKING_RATE = 48_000
#: WhisperX expects 16 kHz mono. Only the ASR input is downsampled.
ASR_RATE = 16_000
#: The windows the noise floor is taken from: 100 ms at the working rate.
#: Short enough that a pause between two phrases holds whole windows of the
#: room. A person who talks most of the time leaves few whole seconds of
#: quiet, and one-second windows read their quiet speech as the room.
FLOOR_WINDOW_SAMPLES = WORKING_RATE // 10
#: Where in the sorted per-window levels the noise floor is taken from. Low
#: enough to sit among the windows where nobody is talking, also in a take
#: with only short pauses; high enough not to be the quietest moment there is.
FLOOR_PERCENTILE = 0.05
#: Below this a window is not room tone, it is nothing. Excluded so that edits,
#: dropouts and muted passages cannot drag the estimate down.
SILENCE_LIMIT_DB = -100.0
#: The windows speech is looked for in: 10 ms at the working rate.
SPEECH_WINDOW_SAMPLES = WORKING_RATE // 100
#: Where a voice is at its strongest, and a breath and a click are not.
VOICE_BAND_HZ = (100, 1000)
INTEGRATED = re.compile(r"^\s+I:\s*(-?[\d.]+) LUFS", re.MULTILINE)
TRUE_PEAK = re.compile(r"^\s+Peak:\s*(-?[\d.]+) dBFS", re.MULTILINE)
#: "Stream #0:0...: Video: h264 ..., 29.97 fps, 29.97 tbr, ..."
FRAME_RATE = re.compile(r"Stream #.*: Video: .*?, ([\d.]+) fps")
#: A video stream that is not cover art, which ffmpeg marks "(attached pic)".
PICTURE = re.compile(r"Stream #.*: Video: (?!.*\(attached pic\))")
#: Containers that hold PCM, so a finished WAV can be muxed in untouched. MP4
#: is not one of them in any player worth relying on.
PCM_CONTAINERS = {".mov", ".mkv"}
#: alimiter limits sample peaks. Run four times over the working rate, the
#: samples land close enough to the inter-sample peaks to limit true peak.
OVERSAMPLED_RATE = 4 * WORKING_RATE
#: The audio of a mastered video: the one lossy encode an episode gets from
#: podio. Transparent for speech.
VIDEO_AUDIO_BITRATE = "192k"
#: Bytes in one sample of the splice: 32-bit, see `decode_command`.
SAMPLE_BYTES = 4
#: Frames passed from the decoder to the encoder at a time: a little over a
#: second. Small beside a take, and large enough that the hand-over is not
#: what the splice waits on.
SPLICE_CHUNK_FRAMES = 65_536
#: What plays a file to a person: it comes with ffmpeg.
PLAYER = "ffplay"
#: The one audio stream podio reads from a file. Every pass names it, so that
#: the stream that is measured is the stream that is rendered: left to itself
#: ffmpeg picks the stream with the most channels, which need not be the first.
FIRST_AUDIO = ("-map", "0:a:0")


def executable() -> str:
    """The ffmpeg to run.

    Which binary this is is not incidental. podio reads ffmpeg's human-readable
    output, and recording needs a build carrying OpenAL — but the installed
    entry point is run from episode directories, where the ambient ffmpeg is
    whatever the machine happens to have rather than the flake's. So the
    package's wrapper sets $PODIO_FFMPEG to the flake's ffmpeg at build time.

    A path that no longer resolves falls back to PATH rather than failing: the
    store path moves whenever the flake is updated, and a stale install should
    still clean an episode. What actually matters about the build is checked
    where it is needed, so nothing dangerous gets through by falling back.
    The fallback is reported once per path, because the ffmpeg that then runs
    is not the one podio was tested against.
    """
    chosen = os.environ.get(FFMPEG_VARIABLE)
    found = chosen and shutil.which(chosen)
    if found:
        return found
    if chosen and chosen not in _REPORTED_MISSING:
        _REPORTED_MISSING.add(chosen)
        print(
            f"podio: ${FFMPEG_VARIABLE} names {chosen}, which is not there; "
            f"using the ffmpeg on PATH. Reinstall podio to use its own.",
            file=sys.stderr,
        )
    return "ffmpeg"


#: The stale $PODIO_FFMPEG paths already reported, so each is said once.
_REPORTED_MISSING: set[str] = set()


def parse_noise_floor(output: str) -> float:
    """Estimate the noise floor from per-window levels.

    A single figure over a whole take is worthless: one digitally silent moment
    drags it to -inf, and a censored or edited take is full of them. Taking a
    low percentile of 100 ms windows instead describes the room during the
    passages where nobody is speaking, which is what a gate needs to know.
    Windows of a second do not: they need whole seconds of quiet, and a
    person who talks most of the time leaves only short pauses.
    """
    levels = sorted(
        value
        for value in (float(m) for m in WINDOW_RMS.findall(output))
        if value > SILENCE_LIMIT_DB
    )
    if not levels:
        raise ValueError(
            "could not estimate a noise floor; every window was silent or the "
            "take is empty"
        )
    return levels[int(len(levels) * FLOOR_PERCENTILE)]


def parse_loudness(output: str) -> tuple[float, float]:
    integrated = INTEGRATED.findall(output)
    peak = TRUE_PEAK.findall(output)
    if not integrated or not peak:
        raise ValueError("ffmpeg reported no loudness summary")
    return float(integrated[-1]), float(peak[-1])


def parse_frame_rate(output: str) -> float:
    """The frame rate of the first video stream ffmpeg describes."""
    match = FRAME_RATE.search(output)
    if not match:
        raise ValueError("ffmpeg reported no video stream with a frame rate")
    return float(match.group(1))


def frame_rate(video: Path) -> float:
    return parse_frame_rate(describe(video))


def _base(source: Path) -> list[str]:
    return [executable(), "-hide_banner", "-nostats", "-y", "-i", str(source)]


def analyse_command(source: Path) -> list[str]:
    """Pass 1: report a level per 100 ms window, write no audio.

    The take is brought to the working rate first, so a window is exactly
    100 ms wide whatever rate the take arrived at — `parse_noise_floor` takes a
    percentile over the windows, and a short window would move the estimate.
    It also measures the audio the chain will actually see, which is what the
    thresholds resolved from this floor are applied to.

    Only the first audio stream is mapped. With no map, ffmpeg hands the null
    muxer the picture too, and decodes every frame of it to throw away.
    """
    chain = _filters(
        f"aresample={WORKING_RATE}",
        f"asetnsamples=n={FLOOR_WINDOW_SAMPLES}",
        "astats=metadata=1:reset=1",
        "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
    )
    return _base(source) + [*FIRST_AUDIO, "-af", chain, "-f", "null", "-"]


def speech_levels_command(source: Path, *, voice_band: bool) -> list[str]:
    """Report a level per 10 ms window, write no audio.

    Over the whole band, or with `voice_band` between the two frequencies of
    VOICE_BAND_HZ. At the working rate, so that a window is as long whatever
    rate the file has, and the two reports of one file have the same windows.

    The last window is not padded to a whole one. It holds the samples the
    file has left, so its level is the level of sound that is there, and the
    sample counts of the windows add up to the length of the file.
    """
    low, high = VOICE_BAND_HZ
    chain = _filters(
        f"aresample={WORKING_RATE}",
        f"highpass=f={low},lowpass=f={high}" if voice_band else "",
        f"asetnsamples=n={SPEECH_WINDOW_SAMPLES}:p=0",
        "astats=metadata=1:reset=1:measure_perchannel=none"
        ":measure_overall=RMS_level+Number_of_samples",
        "ametadata=print:file=-",
    )
    return _base(source) + [*FIRST_AUDIO, "-af", chain, "-f", "null", "-"]


def band_levels_command(source: Path, band: tuple[float, float]) -> list[str]:
    """Report a level per 10 ms window of one band of frequencies, write no
    audio.

    The windows are those of `speech_levels_command`, so the reports of one
    file line up window for window. The band is cut by two highpass and two
    lowpass filters in a row, 24 dB an octave on each side, so that a quiet
    band is not read from what a louder one beside it lets through: with one
    of each, 9 to 16 kHz of a voice read 5 dB higher.

    The filters run on float samples. A 16-bit take is filtered in 16 bits
    otherwise, and a band under its last bit reads as silence: 9 to 16 kHz of
    a 300 Hz tone was -inf, and is -109 dB in float.
    """
    low, high = band
    chain = _filters(
        f"aresample={WORKING_RATE}",
        "aformat=sample_fmts=fltp",
        f"highpass=f={low:g},highpass=f={low:g}",
        f"lowpass=f={high:g},lowpass=f={high:g}",
        f"asetnsamples=n={SPEECH_WINDOW_SAMPLES}:p=0",
        "astats=metadata=1:reset=1:measure_perchannel=none"
        ":measure_overall=RMS_level",
        "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
    )
    return _base(source) + [*FIRST_AUDIO, "-af", chain, "-f", "null", "-"]


def parse_window_levels(output: str) -> list[float]:
    """The level of every window, in order, in dB: `-inf` for a silent one."""
    return [float(level) for level in WINDOW_RMS.findall(output)]


def parse_window_samples(output: str) -> int:
    """The samples of all the windows together: the length of what was read."""
    return sum(int(samples) for samples in WINDOW_SAMPLES.findall(output))


def render_command(source: Path, chain: str, destination: Path) -> list[str]:
    """Pass 2: run the chain into a float working file, metering as it goes.

    The rate is pinned here rather than inside the chain: every stage is
    configured against the working rate and `rnnoise` runs at no other, so it is
    an invariant of the pass and not something a chain can opt out of.
    """
    return _base(source) + [
        *FIRST_AUDIO,
        "-af",
        _filters(f"aresample={WORKING_RATE}", chain, "ebur128=peak=true"),
        "-c:a",
        "pcm_f32le",
        str(destination),
    ]


def excerpt_command(
    source: Path,
    chain: str,
    destination: Path,
    *,
    start: float,
    seconds: float,
    lead: float,
) -> list[str]:
    """Run the chain over one stretch of `source` into a float working file,
    metering what is kept of it.

    The stretch is read from `lead` seconds before `start`, and that lead is
    cut off after the chain: a gate, a compressor and a denoiser have then
    come to rest when the stretch starts, as they have in the whole take.
    Only the stretch is decoded, so an excerpt from the end of a take of an
    hour costs what one from its start does.
    """
    assert 0 <= lead <= start
    return [
        executable(), "-hide_banner", "-nostats", "-y",
        "-ss", f"{start - lead:.3f}", "-t", f"{lead + seconds:.3f}",
        "-i", str(source), *FIRST_AUDIO,
        "-af",
        _filters(
            f"aresample={WORKING_RATE}", chain,
            f"atrim=start={lead:.3f}", "asetpts=PTS-STARTPTS", "ebur128=peak=true",
        ),
        "-c:a", "pcm_f32le", str(destination),
    ]


def gain_command(source: Path, gain_db: float, destination: Path) -> list[str]:
    """One constant gain and nothing else, written at 24-bit and metered."""
    return _base(source) + [
        *FIRST_AUDIO, "-af", f"volume={gain_db:.3f}dB,ebur128=peak=true",
        "-c:a", "pcm_s24le", str(destination),
    ]


def _filters(*fragments: str) -> str:
    """Join filter fragments, skipping the empty ones a bare chain can produce."""
    return ",".join(f for f in fragments if f)


def normalize_command(source: Path, destination: Path, rate: int) -> list[str]:
    """Decode `source` to mono PCM WAV at `rate` Hz — what the ASR model wants."""
    return [
        executable(), "-y", "-i", str(source),
        "-ac", "1", "-ar", str(rate),
        "-f", "wav", str(destination),
    ]


def normalize(source, destination, *, rate: int = ASR_RATE) -> Path:
    """Decode `source` for the ASR model. The take itself is left untouched."""
    _execute(normalize_command(Path(source), Path(destination), rate))
    return Path(destination)


def audio_shape_command(source: Path) -> list[str]:
    """A sliver of `source` as WAV on stdout; its header carries the shape."""
    return [
        executable(), "-v", "error", "-i", str(source), *FIRST_AUDIO,
        "-t", "0.05", "-c:a", "pcm_s16le", "-f", "wav", "-",
    ]


def audio_shape(source) -> tuple[int, int]:
    """The (sample rate, channels) of `source`'s first audio stream.

    Read from a WAV header ffmpeg writes rather than from the text it prints:
    a channel count is a number there, and a layout name here.
    """
    header = _execute(audio_shape_command(Path(source))).stdout
    try:
        with wave.open(io.BytesIO(header), "rb") as described:
            return described.getframerate(), described.getnchannels()
    except (wave.Error, EOFError) as error:
        raise RuntimeError(f"ffmpeg decoded no audio from {source}: {error}") from error


def decode_command(source: Path) -> list[str]:
    """Decode `source` to raw 32-bit samples on stdout, rate and channels kept.

    32-bit because a cleaned take is 24-bit and Python's ``array`` has no
    three-byte type; s32 is the smallest that holds a 24-bit sample without
    loss, and ffmpeg converts back down on the way out.
    """
    return [
        executable(), "-v", "error", "-i", str(source), *FIRST_AUDIO,
        "-c:a", "pcm_s32le", "-f", "s32le", "-",
    ]


def _splice_input(sample_rate: int, channels: int) -> list[str]:
    """Args for reading a spliced take off stdin.

    The splice arrives as the raw bytes of a 32-bit ``array``, which is
    native-endian; every platform podio runs on is little-endian, so ``s32le``
    describes it. Feeding it in saves writing a full-length intermediate WAV and
    reading it back — an hour-long take is about half a gigabyte each way.
    """
    return ["-f", "s32le", "-ar", str(sample_rate), "-ac", str(channels), "-i", "-"]


def write_pcm_command(sample_rate: int, destination: Path, *, channels: int) -> list[str]:
    """Read the splice on stdin, write it at 24-bit — the depth a take arrives at."""
    return [
        executable(), "-y",
        *_splice_input(sample_rate, channels),
        "-c:a", "pcm_s24le",
        str(destination),
    ]


def mux_pcm_command(
    source: Path, sample_rate: int, destination: Path, *, channels: int
) -> list[str]:
    """Read the splice on stdin, put it over `source`'s video."""
    return [
        executable(), "-y",
        "-i", str(source),
        *_splice_input(sample_rate, channels),
        "-map", "0:v?", "-map", "1:a",
        "-c:v", "copy", "-c:a", _audio_codec(destination),
        "-shortest",
        str(destination),
    ]


def decode_chunks(source, *, frame_bytes: int) -> Iterator[bytes]:
    """`source`'s first audio stream as raw 32-bit samples, a chunk at a time.

    Every chunk is a whole number of frames. A take is never held in memory:
    an hour of it is most of a gigabyte, and prep runs several at once.
    """
    assert frame_bytes > 0
    assert frame_bytes % SAMPLE_BYTES == 0
    command = decode_command(Path(source))
    with tempfile.TemporaryFile() as errors:
        process = _start(subprocess.Popen, command, stdout=subprocess.PIPE, stderr=errors)
        assert process.stdout is not None
        try:
            while chunk := process.stdout.read(SPLICE_CHUNK_FRAMES * frame_bytes):
                # A read is short only at the end, so only the end can be torn.
                if len(chunk) % frame_bytes:
                    raise RuntimeError(f"ffmpeg stopped inside a frame of {source}")
                yield chunk
            if process.wait() != 0:
                raise RuntimeError(_failure(command, errors))
        finally:
            process.stdout.close()
            _stop(process)


def feed(command: list[str], chunks: Iterable[bytes]) -> None:
    """Run ffmpeg, writing `chunks` to its stdin as they are produced."""
    with tempfile.TemporaryFile() as errors:
        process = _start(
            subprocess.Popen, command,
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
        )
        assert process.stdin is not None
        try:
            try:
                for chunk in chunks:
                    process.stdin.write(chunk)
                process.stdin.close()
            except BrokenPipeError:
                # ffmpeg stopped reading. -shortest does that when the picture
                # ends first; otherwise its exit status below says why.
                pass
            if process.wait() != 0:
                raise RuntimeError(_failure(command, errors))
        finally:
            _stop(process)


def _stop(process: subprocess.Popen) -> None:
    """Leave no ffmpeg behind when the other end of its pipe has given up."""
    if process.poll() is None:
        process.kill()
        process.wait()


def _failure(command: list[str], errors) -> str:
    errors.seek(0)
    return f"ffmpeg failed:\n  {' '.join(command)}\n\n{_text(errors.read()).strip()}"


def _audio_codec(destination: Path) -> str:
    """What a video can carry: PCM where the container holds it, else AAC.

    A container that carries PCM keeps the audio bit-for-bit; anywhere else it
    has to be encoded, and the censored track loses a generation.
    """
    return "pcm_s24le" if Path(destination).suffix.lower() in PCM_CONTAINERS else "aac"


def measure_command(source: Path) -> list[str]:
    """Meter a file's loudness and true peak, writing nothing."""
    return _base(source) + [
        *FIRST_AUDIO, "-af", "ebur128=peak=true", "-f", "null", "-",
    ]


def level_command(source: Path, gain_db: float, destination: Path) -> list[str]:
    """Gain to the delivery loudness, limit the peaks that pushes over, and
    meter the result.

    `level=false` because alimiter otherwise re-normalises its output, and
    `latency=true` so its look-ahead does not move the audio off the picture.
    """
    limiter = (
        f"alimiter=limit={db_to_linear(LIMITER_CEILING_DB):.5f}"
        ":level=false:latency=true"
    )
    chain = _filters(
        f"volume={gain_db:g}dB",
        f"aresample={OVERSAMPLED_RATE}",
        limiter,
        f"aresample={WORKING_RATE}",
        "ebur128=peak=true",
    )
    return _base(source) + [
        *FIRST_AUDIO, "-af", chain, "-c:a", "pcm_s24le", str(destination),
    ]


def encode_video_command(
    video: Path,
    audio: Path,
    destination: Path,
    audio_delay_s: float = 0.0,
    *,
    pad: bool = False,
    comment: str | None = None,
) -> list[str]:
    """Put finished audio over `video`'s picture, the picture untouched.

    The audio stays 24-bit PCM where `destination` carries it (.mov, .mkv) and
    is encoded to AAC anywhere else. A positive `audio_delay_s` holds the audio
    back behind silence; a negative one cuts its head.

    -shortest ends the file with its shortest stream. With `pad`, the audio
    runs on in silence for as long as it is asked, so the shortest stream is
    the picture and no frame of it is lost to audio that ends first. Pad only
    over a picture: with nothing else to end it, padded audio never ends.
    """
    filters = []
    if audio_delay_s > 0:
        filters = [f"adelay=delays={audio_delay_s * 1000:g}:all=1"]
    elif audio_delay_s < 0:
        filters = [f"atrim=start={-audio_delay_s:g}", "asetpts=PTS-STARTPTS"]
    if pad:
        filters.append("apad")
    codec = _audio_codec(destination)
    return [
        executable(), "-hide_banner", "-y",
        "-i", str(video),
        "-i", str(audio),
        "-map", "0:v?", "-map", "1:a", "-map_metadata", "0",
        *(["-metadata", f"comment={comment}"] if comment else []),
        *(["-af", ",".join(filters)] if filters else []),
        "-c:v", "copy", "-c:a", codec,
        *(["-b:a", VIDEO_AUDIO_BITRATE] if codec == "aac" else []),
        "-movflags", "+faststart",
        "-shortest",
        str(destination),
    ]


def parse_has_picture(output: str) -> bool:
    """Whether ffmpeg describes a video stream that is a picture in time.

    Cover art is a video stream of one frame. It is not a picture to keep
    audio in step with, and it would end a padded file after that one frame.
    """
    return bool(PICTURE.search(output))


def has_picture(source: Path) -> bool:
    return parse_has_picture(describe(source))


def describe(source: Path) -> str:
    # With no output named, ffmpeg describes its input and then fails.
    return probe([executable(), "-hide_banner", "-i", str(source)])


def encode_video(
    video,
    audio,
    destination,
    *,
    audio_delay_s: float = 0.0,
    comment: str | None = None,
) -> Path:
    """Write `audio` over `video`'s picture, as long as the picture is."""
    run(encode_video_command(
        Path(video), Path(audio), Path(destination), audio_delay_s,
        pad=has_picture(Path(video)), comment=comment,
    ))
    return Path(destination)


def tag_command(audio: Path, destination: Path, comment: str) -> list[str]:
    """Copy `audio` to `destination` sample for sample, with a comment on it."""
    return [
        executable(), "-hide_banner", "-y",
        "-i", str(audio),
        "-c:a", "copy", "-metadata", f"comment={comment}",
        str(destination),
    ]


@contextmanager
def whole(destination: Path) -> Iterator[Path]:
    """A path to write `destination` at; it becomes `destination` only if the
    block ends without an error.

    ffmpeg writes its output as it goes, so a run that fails or is killed
    leaves part of a file. Under the final name that part looks like a result.
    The name written to keeps the suffix, because the suffix is how ffmpeg
    picks the container, and is hidden, so nothing takes it for a take.
    """
    partial = destination.with_name(f".{destination.name}")
    try:
        yield partial
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def _start(starter, command: list[str], **options):
    """Start ffmpeg with `starter`, or say plainly that there is none to start.

    The only failure here that a person can fix: every other one is ffmpeg's
    own, and ffmpeg reports it.
    """
    try:
        return starter(command, **options)
    except (FileNotFoundError, PermissionError) as error:
        raise RuntimeError(
            f"cannot run ffmpeg ({command[0]}: {error.strerror}); install an "
            f"ffmpeg with the OpenAL capture device, or set ${FFMPEG_VARIABLE} "
            f"to the path of one"
        ) from None


def _execute(
    command: list[str], stdin: bytes | None = None
) -> subprocess.CompletedProcess:
    """Run ffmpeg, optionally feeding it `stdin`. Pipes stay binary; only the
    diagnostics ffmpeg writes are decoded, and never strictly."""
    result = _start(subprocess.run, command, input=stdin, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed:\n  {' '.join(command)}\n\n{_text(result.stderr).strip()}"
        )
    return result


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def run(command: list[str]) -> str:
    """Run ffmpeg, returning stderr — where its summaries are printed."""
    return _text(_execute(command).stderr)


def probe(command: list[str]) -> str:
    """Run ffmpeg and return everything it said, whatever it exited with.

    Asking a device what it has is not a successful run: `-list_devices` prints
    what it found and then fails to open the input it was never given, and
    `-sources` prints its own error rather than returning one. The output is
    the result here, so the exit status is not consulted — and which stream it
    arrives on depends on which backend answered, so both are read.
    """
    result = _start(subprocess.run, command, capture_output=True)
    return _text(result.stdout) + _text(result.stderr)


def attach(command: list[str]) -> int:
    """Run ffmpeg on the terminal rather than around it.

    Recording is the one thing podio does that a person watches and decides the
    end of, so ffmpeg keeps the streams: its running counter is the feedback
    that the microphone is live, and its stdin is what `q` stops it with.
    """
    return _start(subprocess.run, command).returncode


def player() -> str | None:
    """The ffplay to play a file with, or None when there is none.

    The one beside the ffmpeg podio runs, so that the two are of one build;
    else the one on PATH.
    """
    ffmpeg = shutil.which(executable())
    beside = shutil.which(str(Path(ffmpeg).with_name(PLAYER))) if ffmpeg else None
    return beside or shutil.which(PLAYER)


def play(paths: list[Path]) -> None:
    """Play each of `paths` to its end, one after the other, with no window.

    Raises RuntimeError that names the files when there is no player: they
    can then be played with any other.
    """
    found = player()
    if found is None:
        raise RuntimeError(
            f"no {PLAYER} to play with, beside ffmpeg or on PATH; play these "
            f"with any player: {', '.join(str(path) for path in paths)}"
        )
    for path in paths:
        # No stdin: a player that reads the keys would take the ones meant
        # for podio.
        result = _start(
            subprocess.run,
            [found, "-nodisp", "-autoexit", "-loglevel", "error", str(path)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"{PLAYER} could not play {path}: {_text(result.stderr).strip()}"
            )


def run_stdout(command: list[str]) -> str:
    """Run ffmpeg, returning stdout — where ametadata writes."""
    return _text(_execute(command).stdout)
