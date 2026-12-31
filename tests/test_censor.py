"""Blood decodes once; the model sees the normalized take, the audit names the original."""

import json
import os
import shutil
import sys
import wave

from blood.judge.blackbox import main


def test_detect_uses_matching_underscore_names_and_the_original_source(tmp_path, monkeypatch):
    audio = tmp_path / "ian.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(2 * 48000 * 2 * 2))
    # The helper asserts the input is mono 16 kHz s16. Count decodes too:
    # once via the selected ffmpeg, never a second time inside the model.
    decodes = tmp_path / "decodes"
    decoder = tmp_path / "ffmpeg"
    decoder.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"with open({str(decodes)!r}, 'a') as log: print(json.dumps(sys.argv[1:]), file=log)\n"
        f"os.execv({shutil.which('ffmpeg')!r}, sys.argv)\n"
    )
    decoder.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    manifest = tmp_path / "ian_manifest.json"
    rules = tmp_path / "words.toml"
    rules.write_text('terms = ["damn"]\n')
    calls = tmp_path / "requests"
    monkeypatch.setenv("PODIO_TEST_CALLS", str(calls))
    monkeypatch.setenv("PODIO_TEST_WORDS", json.dumps([
        dict(text="damn", start=1.0, end=1.4, confidence=0.9, chars=[]),
    ]))
    assert main(["debug", "detect", str(audio), "--out", str(manifest), "--wordlist", str(rules)]) == 0
    assert manifest.exists()
    transcript = tmp_path / "ian_transcript.json"
    assert transcript.exists()
    request, = json.loads(calls.read_text())
    decoded, = decodes.read_text().splitlines()
    assert json.loads(decoded) == ["-y", "-i", str(audio), "-ac", "1", "-ar", "16000", "-f", "wav", request[0]]
    audit = json.loads(manifest.read_text())
    assert len(audit["spans"]) == 1
    assert audit["audio_path"] == json.loads(transcript.read_text())["audio_path"] == str(audio)
