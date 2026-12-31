"""WhisperX boundary: mono 16 kHz s16 WAV, model/device/language/threads/batch -> JSON words."""

import json
import os
import sys
import threading
import time
import warnings
import wave
from contextlib import contextmanager, redirect_stdout


def words_from_segments(segments):
    words = []
    for segment in segments:
        listed = segment.get("words", [])
        runs = []
        run = []
        for c in segment.get("chars") or []:
            if c["char"].isspace():
                if run:
                    runs.append(run)
                    run = []
            else:
                run.append(dict(text=c["char"],
                                start=float(c["start"]) if "start" in c else None,
                                end=float(c["end"]) if "end" in c else None))
        if run:
            runs.append(run)
        # Never put a time on the wrong letter. An inconsistent segment
        # has word times only, so Blood will censor a stem's entire word.
        if ["".join(c["text"] for c in r) for r in runs] != [w["word"] for w in listed]:
            runs = [[] for _ in listed]
        for w, chars in zip(listed, runs, strict=True):
            if "start" in w and "end" in w:
                words.append(dict(text=w["word"], start=float(w["start"]), end=float(w["end"]),
                                  confidence=float(w.get("score", 1.0)), chars=chars))
    return words


@contextmanager
def heartbeat(label):
    stop = threading.Event()
    start = time.monotonic()

    def tick():
        while not stop.wait(15):
            print(f"  … {label} ({time.monotonic() - start:.0f}s)", file=sys.stderr, flush=True)

    thread = threading.Thread(target=tick, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)


def align(path, model, device, language, threads, batch):
    import numpy as np
    import torch
    import whisperx

    torch.set_num_threads(threads)
    with wave.open(path) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise ValueError("expected 16 kHz mono 16-bit WAV")
        # Exactly whisperx.load_audio's scaling. Blood has already run ffmpeg.
        audio = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(np.float32) / 32768.0
    recognizer = whisperx.load_model(model, device, compute_type="int8", language=language, threads=threads)
    with heartbeat("transcribing (VAD + ASR)"):
        result = recognizer.transcribe(audio, batch_size=batch)
    aligner, meta = whisperx.load_align_model(language_code=language, device=device)
    with heartbeat("aligning word timestamps"):
        return whisperx.align(result["segments"], aligner, meta, audio, device,
                              return_char_alignments=True)["segments"]


def main():
    _, path, model, device, language, threads, batch = sys.argv
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    # WhisperX writes logs on stdout; the protocol has one JSON document only.
    with redirect_stdout(sys.stderr), warnings.catch_warnings():
        # pyannote never needs its optional decoder: the model gets an array.
        warnings.filterwarnings("ignore", message="(?s).*torchcodec is not installed correctly.*")
        segments = align(path, model, device, language, int(threads), int(batch))
    json.dump(words_from_segments(segments), sys.stdout, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
