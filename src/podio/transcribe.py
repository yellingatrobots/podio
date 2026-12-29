"""Speech-to-text with word-level timestamps.

`Transcriber` is the public interface the pipeline depends on. Tests inject a
fake; the real implementation wraps WhisperX and is imported lazily so the heavy
ML stack is only touched when actually transcribing.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

from . import ffmpeg
from .manifest import Char, Word

#: What detection runs with unless told otherwise. `base.en` is the fast
#: model; `large-v3` hears more and takes longer.
MODEL = "base.en"
ASR_DEVICE = "cpu"
LANGUAGE = "en"
#: The threads that transcription uses, for all the files at the same time.
#: More than the fast cores of the machine makes it slower: each step waits
#: for its last thread. Two files with 8 threads each on 8 fast cores took
#: more than two times as long as with 4 each.
THREADS = min(8, os.cpu_count() or 1)
#: The stretches of speech that Whisper hears at the same time. The words and
#: their times are the same as with one at a time.
BATCH_SIZE = 16


@contextmanager
def _heartbeat(label: str, interval: float = 15.0) -> Iterator[None]:
    """Print `label` with elapsed seconds every `interval` while the block runs.

    WhisperX's VAD/ASR can run silently for minutes; this reassures a watching
    human that the process is working rather than hung. Emits to stderr so it
    never mixes with the manifest/transcript paths printed on stdout.
    """
    stop = threading.Event()
    start = time.monotonic()

    def tick() -> None:
        while not stop.wait(interval):
            print(f"  … {label} ({time.monotonic() - start:.0f}s)", file=sys.stderr, flush=True)

    thread = threading.Thread(target=tick, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)


@contextmanager
def _without_torchcodec_warning() -> Iterator[None]:
    """Silence pyannote's warning that torchcodec cannot decode audio.

    Nothing here asks it to. `whisperx.load_audio` shells out to the ffmpeg CLI
    and the waveform is passed on as an array, so pyannote is never handed a
    path to open — the warning fires from an import, not from a failure.

    It is also not fixable where podio runs: torchcodec wants FFmpeg 4-7
    (libavutil.56-59), the flake's ffmpeg is newer and podio parses its
    output, and the shipped dylibs carry no LC_RPATH to find a libavutil
    with anyway. Only this one message is filtered; everything else still surfaces.
    """
    with warnings.catch_warnings():
        # (?s) so . spans newlines: filterwarnings anchors its pattern at the
        # start of the message, and this one opens with a blank line.
        warnings.filterwarnings(
            "ignore", message="(?s).*torchcodec is not installed correctly.*"
        )
        yield


@contextmanager
def podio_ffmpeg_on_path() -> Iterator[None]:
    """Put podio's own ffmpeg first on PATH while the block runs.

    `whisperx.load_audio` runs a bare `ffmpeg`, so without this it decodes
    with whatever the machine has, and a machine with none fails there.
    """
    chosen = ffmpeg.executable()
    if os.path.dirname(chosen) == "":
        yield
        return
    before = os.environ.get("PATH", "")
    os.environ["PATH"] = os.pathsep.join(
        part for part in (os.path.dirname(chosen), before) if part
    )
    try:
        yield
    finally:
        os.environ["PATH"] = before


class Transcriber(Protocol):
    """Turns an audio file into timestamped words.

    Takes the file as it is and decodes whatever its model wants; callers hand
    over the take, not a copy converted on the model's behalf.
    """

    def transcribe(self, audio_path: str) -> list[Word]:
        ...


class WhisperXTranscriber:
    """Word-level ASR via WhisperX (Whisper + wav2vec2 forced alignment).

    WhisperX is imported inside `transcribe` so importing this module — and
    running the test suite — never requires torch. It is a hard dependency all
    the same, supplied by the flake (or `uv sync`).
    """

    def __init__(
        self,
        model_size: str = MODEL,
        device: str = ASR_DEVICE,
        compute_type: str = "int8",
        language: str = LANGUAGE,
        threads: int = THREADS,
    ):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self.threads = threads

    def transcribe(self, audio_path: str) -> list[Word]:
        with _without_torchcodec_warning():
            import torch  # lazy: keeps torch out of the pure path
            import whisperx

            # Whisper takes its number of threads as an argument. The voice
            # detection and the alignment are torch, which uses every core.
            torch.set_num_threads(self.threads)

            # WhisperX operates on a loaded waveform, not a path. load_audio
            # shells out to ffmpeg for mono 16 kHz PCM, which is the decode this
            # model wants — nothing upstream needs to prepare the take for it.
            with podio_ffmpeg_on_path():
                audio = whisperx.load_audio(audio_path)

            model = whisperx.load_model(
                self.model_size,
                self.device,
                compute_type=self.compute_type,
                language=self.language,
                threads=self.threads,
            )
            with _heartbeat("transcribing (VAD + ASR)"):
                result = model.transcribe(audio, batch_size=BATCH_SIZE)

            align_model, meta = whisperx.load_align_model(
                language_code=self.language, device=self.device
            )
            with _heartbeat("aligning word timestamps"):
                aligned = whisperx.align(
                    result["segments"], align_model, meta, audio, self.device,
                    return_char_alignments=True,
                )
        return words_from_segments(aligned["segments"])


def words_from_segments(segments: list[dict]) -> list[Word]:
    """The words of WhisperX's aligned segments, each with its characters.

    A segment lists its words, and with `return_char_alignments` its
    characters, spaces included: each run of characters between spaces is
    one word, in order. Where the runs do not spell the words, the segment's
    words get no characters, and a stem in them is bleeped whole.
    """
    words: list[Word] = []
    for segment in segments:
        listed = segment.get("words", [])
        runs = _character_runs(segment.get("chars") or [])
        if [run_text for run_text, _ in runs] != [w["word"] for w in listed]:
            runs = [("", ())] * len(listed)
        for w, (_, chars) in zip(listed, runs, strict=True):
            # Alignment can drop timestamps for non-speech tokens; skip them.
            if "start" not in w or "end" not in w:
                continue
            words.append(Word(
                text=w["word"],
                start=float(w["start"]),
                end=float(w["end"]),
                confidence=float(w.get("score", 1.0)),
                chars=chars,
            ))
    return words


def _character_runs(chars: list[dict]) -> list[tuple[str, tuple[Char, ...]]]:
    """WhisperX's characters split at whitespace: (text, characters) a word."""
    runs: list[tuple[str, tuple[Char, ...]]] = []
    current: list[Char] = []
    for c in [*chars, {"char": " "}]:
        if c["char"].isspace():
            if current:
                runs.append(("".join(x.text for x in current), tuple(current)))
                current = []
            continue
        current.append(Char(
            c["char"],
            float(c["start"]) if "start" in c else None,
            float(c["end"]) if "end" in c else None,
        ))
    return runs
