"""The WhisperX adapter, without WhisperX: what it hands over and reads back."""

import os
import shutil

from podio.ffmpeg import FFMPEG_VARIABLE
from podio.transcribe import podio_ffmpeg_on_path


def fake_ffmpeg(directory):
    directory.mkdir()
    binary = directory / "ffmpeg"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    return binary


def test_whisperx_decodes_with_podio_s_ffmpeg(tmp_path, monkeypatch):
    """WhisperX runs a bare `ffmpeg`; podio's own has to be the one found."""
    ambient = fake_ffmpeg(tmp_path / "ambient")
    baked = fake_ffmpeg(tmp_path / "baked")
    monkeypatch.setenv("PATH", str(ambient.parent))
    monkeypatch.setenv(FFMPEG_VARIABLE, str(baked))

    with podio_ffmpeg_on_path():
        assert shutil.which("ffmpeg") == str(baked)
    assert os.environ["PATH"] == str(ambient.parent)


def test_without_a_baked_ffmpeg_the_path_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv(FFMPEG_VARIABLE, raising=False)
    with podio_ffmpeg_on_path():
        assert os.environ["PATH"] == str(tmp_path)


from podio.manifest import Char, Transcript, Word  # noqa: E402
from podio.transcribe import words_from_segments  # noqa: E402


def chars(text: str, start: float, untimed: str = "") -> list[dict]:
    """WhisperX's chars: a dict per character, the times left out when unaligned."""
    out = []
    for i, c in enumerate(text):
        if c in untimed:
            out.append({"char": c})
        else:
            out.append({"char": c, "start": start + i / 10, "end": start + (i + 1) / 10,
                        "score": 0.9})
    return out


def test_each_word_gets_the_times_of_its_own_characters():
    segment = {
        "words": [{"word": "you", "start": 0.0, "end": 0.3, "score": 0.9},
                  {"word": "shitbird!", "start": 0.4, "end": 1.3, "score": 0.8}],
        "chars": chars("you shitbird!", 0.0),
    }
    you, shitbird = words_from_segments([segment])
    assert [c.text for c in shitbird.chars] == list("shitbird!")
    assert shitbird.chars[0] == Char("s", 0.4, 0.5)
    assert (you.text, you.start, you.end, you.confidence) == ("you", 0.0, 0.3, 0.9)


def test_an_untimed_character_keeps_its_place():
    segment = {
        "words": [{"word": "a1", "start": 0.0, "end": 0.2}],
        "chars": chars("a1", 0.0, untimed="1"),
    }
    [word] = words_from_segments([segment])
    assert word.chars[1] == Char("1", None, None)


def test_characters_that_do_not_spell_the_words_are_not_used():
    """Times put on the wrong letters would bleep the wrong part of a word."""
    segment = {
        "words": [{"word": "shitbird", "start": 0.0, "end": 0.8}],
        "chars": chars("shitbirds", 0.0),
    }
    [word] = words_from_segments([segment])
    assert word.chars == ()
    assert (word.start, word.end) == (0.0, 0.8)


def test_a_segment_without_characters_gives_words_without_them():
    [word] = words_from_segments([{"words": [{"word": "hi", "start": 0, "end": 1}]}])
    assert word.chars == ()
    assert word.confidence == 1.0


def test_a_word_alignment_left_untimed_is_dropped():
    segment = {"words": [{"word": "hi"}, {"word": "there", "start": 1, "end": 2}]}
    assert [w.text for w in words_from_segments([segment])] == ["there"]


def test_the_transcript_leaves_the_characters_out():
    word = Word("hi", 0.0, 0.2, chars=(Char("h", 0.0, 0.1), Char("i", 0.1, 0.2)))
    [written] = Transcript(audio_path="a.wav", words=[word]).to_dict()["words"]
    assert written == {"text": "hi", "start": 0.0, "end": 0.2, "confidence": 1.0}
