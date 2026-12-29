"""Prep: one source file in, one file out, ready for the NLE.

    NAME.mp4 (or NAME.wav) ──▶ clean ──▶ -16 LUFS ──▶ detect ──▶ bleep
                           ──▶ NAME_prepped.mov (or NAME_prepped.wav)

Every intermediate lives in a working directory that is thrown away, unless
the caller asks to keep it. Each file is independent of the others, so they
run in parallel processes, and one failing never stops the rest.
"""

from __future__ import annotations

import multiprocessing
import tempfile
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import __version__, censor, ffmpeg
from .clean import process, report, write_sidecar
from .config import Take, load_take
from .deliver import measure
from .detect import Detection
from .levels import TARGET_LUFS, TRUE_PEAK_LIMIT_DB, meets_delivery
from .rigs import Rigs
from .stages import check_chain
from .transcribe import THREADS, WhisperXTranscriber
from .wordlist import WordList

OUTPUT_SUFFIX = "_prepped"
#: What a prepped video is written as, whatever the source was: the container
#: that carries the audio as PCM, so nothing is encoded before the master.
VIDEO_SUFFIX = ".mov"


@dataclass(frozen=True)
class Job:
    take: Take
    media: Path
    output: Path
    #: None when nothing is to be bleeped.
    wordlist: Path | None
    detection: Detection
    rnnoise_models: Path
    #: Where intermediates are kept; None throws them away.
    keep: Path | None
    #: The take's audio delay in seconds, at the frame rate of its picture.
    #: Zero for a file with no picture.
    audio_delay_s: float = 0.0


def output_path(media: Path) -> Path:
    suffix = ".wav" if _is_wav(media) else VIDEO_SUFFIX
    return media.with_name(f"{media.stem}{OUTPUT_SUFFIX}{suffix}")


def plan(
    files: list[Path],
    *,
    rigs: Rigs,
    rig: str | None = None,
    bleep: bool,
    wordlist: Path | None,
    default_wordlist: Path,
    detection: Detection,
    rnnoise_models: Path,
    keep_temp: Path | None,
) -> list[Job]:
    """Resolve every file's take, rig, chain and wordlist before any work.

    Raises ValueError on the first file that cannot be prepped, so a typo costs
    a second rather than the minutes another file has already spent. Whatever
    can be known without rendering is found here: a setting a stage does not
    have, an RNNoise model that is not on disk, a wordlist that does not
    load, a picture with no frame rate to count an audio delay in.
    """
    jobs = []
    for file in files:
        media = Path(file)
        if not media.exists():
            raise ValueError(f"no file at {media}")
        take = load_take(media, rigs, rig)
        try:
            check_chain(take.chain, rnnoise_models)
        except ValueError as error:
            raise ValueError(f"{media.name}: {error}") from None
        chosen = None
        if bleep:
            chosen = wordlist or take.censor.wordlist or default_wordlist
            WordList.from_file(chosen)
        keep = keep_temp / take.name if keep_temp else None
        jobs.append(Job(
            take, media, output_path(media), chosen, detection, rnnoise_models, keep,
            audio_delay_s=_audio_delay_s(take, media),
        ))

    if keep_temp:
        names = [job.take.name for job in jobs]
        doubled = sorted({n for n in names if names.count(n) > 1})
        if doubled:
            raise ValueError(
                f"--keep-temp keeps each file under its name, and "
                f"{', '.join(doubled)} is given more than once"
            )
    return jobs


def _is_wav(media: Path) -> bool:
    return media.suffix.lower() == ".wav"


def _audio_delay_s(take: Take, media: Path) -> float:
    """The take's audio delay in seconds; zero where no delay applies.

    A .wav has no picture to delay the audio against, and prep says so when it
    gets there. Any other file has to have a picture with a frame rate.
    """
    frames = take.audio_delay_frames
    if not frames or _is_wav(media):
        return 0.0
    try:
        return frames / ffmpeg.frame_rate(media)
    except ValueError as error:
        raise ValueError(
            f"{media.name}: audio_delay_frames = {frames} counts frames of a "
            f"picture, and {error}; for a file with no picture, set "
            f"[takes.{take.name}] audio_delay_frames = 0 in audio.toml"
        ) from None


@contextmanager
def _workdir(keep: Path | None) -> Iterator[Path]:
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        yield keep
        return
    with tempfile.TemporaryDirectory(prefix="podio_") as tmp:
        yield Path(tmp)


def prep_one(job: Job, threads: int = THREADS) -> Path:
    """Prep one file and return what was written. `threads` is for the
    transcription."""
    name = job.take.name
    with _workdir(job.keep) as work:
        result = process(
            job.take, job.rnnoise_models, work, work / f"{name}_cleaned.wav"
        )
        audio = result.output
        # Carried in the file: a take prepped with --no-bleep has the name
        # and the loudness of a censored one, and nothing else to tell them
        # apart.
        censored = "not bleeped"
        if job.wordlist:
            detection = job.detection
            transcriber = WhisperXTranscriber(
                model_size=detection.model, device=detection.asr_device,
                language=detection.language, threads=threads,
            )
            manifest, spans = censor.detect_into(
                audio, work, name, WordList.from_file(job.wordlist), transcriber,
                inset=detection.inset, min_confidence=detection.min_confidence,
            )
            report(f"{name:6} detected {spans} span(s)")
            audio = censor.splice(audio, manifest, work, name)
            censored = f"{spans} span(s) bleeped"
        comment = f"podio {__version__}: {censored}"
        write_sidecar(work / "audio_analysis.toml", [result])

        frames = job.take.audio_delay_frames
        if _is_wav(job.media):
            if frames:
                report(
                    f"{name:6} audio_delay_frames = {frames} not applied: "
                    f"{job.media.name} has no picture to sync to"
                )
            with ffmpeg.whole(job.output) as written:
                ffmpeg.run(ffmpeg.tag_command(audio, written, comment))
        else:
            if frames:
                report(
                    f"{name:6} audio delayed {frames} frame(s), "
                    f"{job.audio_delay_s * 1000:+.1f} ms"
                )
            with ffmpeg.whole(job.output) as written:
                ffmpeg.encode_video(
                    job.media, audio, written,
                    audio_delay_s=job.audio_delay_s, comment=comment,
                )
    # Metered as written: this is the file the NLE gets.
    delivered = measure(job.output)
    if not meets_delivery(delivered.integrated_lufs, delivered.true_peak_db):
        report(
            f"{name:6} WARN  {job.output.name} is I {delivered.integrated_lufs:.1f} "
            f"LUFS  TP {delivered.true_peak_db:.1f} dB, outside "
            f"{TARGET_LUFS:g} LUFS / {TRUE_PEAK_LIMIT_DB:g} dBTP"
        )
    report(f"{name:6} wrote {job.output} ({censored})")
    return job.output


def threads_each(files: int) -> int:
    """The transcription threads of one file when `files` run at the same time."""
    return max(1, THREADS // files)


def run(jobs: list[Job], parallel: int) -> int:
    """Prep every job; return how many failed.

    One at a time runs in this process. More each get their own: WhisperX and
    ffmpeg hold the GIL or a subprocess, so threads would gain nothing. The
    files that run at the same time divide the threads of the transcription.
    """
    assert parallel >= 1
    failed = 0
    if parallel == 1 or len(jobs) <= 1:
        for job in jobs:
            failed += _report_failure(job, lambda job=job: prep_one(job))
        return failed

    parallel = min(parallel, len(jobs))
    threads = threads_each(parallel)
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=parallel, mp_context=context) as pool:
        futures = [(job, pool.submit(prep_one, job, threads)) for job in jobs]
        for job, future in futures:
            failed += _report_failure(job, future.result)
    return failed


def _report_failure(job: Job, outcome) -> int:
    """Run `outcome`; a failure is reported against its file, not raised.

    Each file is independent, so one failing must not cost the others.
    """
    try:
        outcome()
    except Exception as error:  # every failure of one file, reported, not hidden
        report(f"{job.take.name:6} FAILED {job.media}: {error}")
        if job.output.exists():
            report(
                f"{job.take.name:6} NOTE   {job.output.name} is left from an "
                f"earlier run"
            )
        return 1
    return 0
