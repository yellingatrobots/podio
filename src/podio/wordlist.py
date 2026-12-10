"""Profanity matching: load a configurable wordlist and find censor spans.

Terms and phrases match whole words only, never substrings — that avoids the
Scunthorpe problem (bleeping "class", "assassin", "cockpit"). Stems are the one
exception, and only because a wordlist lists them: a stem matches inside a
word, and only its own letters are bleeped, so "shitbird" is heard as a tone
and then "bird". An allowlist provides explicit exceptions to both.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .manifest import CensorSpan, Word
from .text import normalize

#: What `normalize` strips from the front of a word, found the same way.
_LEADING_PUNCT = re.compile(r"^\W+")


@dataclass(frozen=True)
class Entry:
    """One wordlist rule."""

    term: str                # canonical/display term
    tokens: tuple[str, ...]  # normalized token(s); >1 means a phrase


WORDLIST_KEYS = {"terms", "allowlist", "stems"}


def _words(data: dict, key: str) -> list[str]:
    """The list of strings under `key`, empty when the key is not there."""
    words = data.get(key, [])
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ValueError(f"{key} must be a list of words in quotes")
    return words


def _tokens(term: str, key: str) -> tuple[str, ...]:
    """A term as its normalized words. An empty token would match every
    stray dash the ASR hears, so a term that yields one is refused."""
    tokens = tuple(normalize(word) for word in term.split())
    if not tokens or "" in tokens:
        raise ValueError(f"{key}: {term!r} has a word with no letters or digits")
    return tokens


class WordList:
    """A loaded wordlist: exact terms, multi-word phrases, and an allowlist."""

    def __init__(
        self, exact: dict, phrases: list[Entry], allowlist: set,
        stems: Sequence[Entry] = (),
    ):
        self._exact = exact                       # normalized token -> Entry
        # Longest phrases first so "son of a bitch" wins over any shorter overlap.
        self._phrases = sorted(phrases, key=lambda e: len(e.tokens), reverse=True)
        self._allowlist = allowlist               # set of normalized tokens
        # Longest first, so of two stems at one place the longer is bleeped.
        self._stems = sorted(stems, key=lambda e: len(e.tokens[0]), reverse=True)

    @classmethod
    def from_dict(cls, data: dict) -> WordList:
        """A wordlist from its parsed TOML. Raises ValueError for anything
        that would leave it censoring something other than what was written:
        a misspelled key, a string where a list goes, a term with no letters.
        """
        unknown = sorted(set(data) - WORDLIST_KEYS)
        if unknown:
            raise ValueError(
                f"unknown setting {', '.join(unknown)}; "
                f"expected {', '.join(sorted(WORDLIST_KEYS))}"
            )
        if "terms" not in data:
            raise ValueError("no terms: a wordlist lists the terms to censor")
        allowlist = {
            token
            for word in _words(data, "allowlist")
            for token in _tokens(word, "allowlist")
        }
        exact: dict = {}
        phrases: list[Entry] = []
        for term in _words(data, "terms"):
            entry = Entry(term=term, tokens=_tokens(term, "terms"))
            if len(entry.tokens) > 1:
                phrases.append(entry)
            else:
                exact[entry.tokens[0]] = entry
        stems = []
        for stem in _words(data, "stems"):
            entry = Entry(term=stem, tokens=_tokens(stem, "stems"))
            if len(entry.tokens) != 1:
                raise ValueError(f"stems: {stem!r} is not one word")
            stems.append(entry)
        return cls(exact, phrases, allowlist, stems)

    @classmethod
    def from_file(cls, path) -> WordList:
        """The wordlist in the TOML file at `path`. Raises ValueError, naming
        the file, when it cannot be read as one."""
        try:
            with Path(path).open("rb") as f:
                return cls.from_dict(tomllib.load(f))
        except FileNotFoundError:
            raise ValueError(f"no wordlist at {path}") from None
        except ValueError as error:  # a TOML error is one too
            raise ValueError(f"{path}: {error}") from None

    def match_at(self, norms: Sequence[str], i: int) -> tuple[Entry | None, int]:
        """Return (entry, length) for the longest whole match starting at i.

        length is how many words the match consumes; (None, 0) means no match.
        Allowlisted tokens are never matched. A token that holds a stem is not
        matched whole here: `stems_in` gives the stem, which wins over a term.
        """
        if norms[i] in self._allowlist:
            return None, 0

        for entry in self._phrases:
            k = len(entry.tokens)
            window = tuple(norms[i:i + k])
            if window == entry.tokens and not any(t in self._allowlist for t in window):
                return entry, k

        if self.stems_in(norms[i]):
            return None, 0
        entry = self._exact.get(norms[i])
        if entry is not None:
            return entry, 1

        return None, 0

    def stems_in(self, norm: str) -> list[tuple[Entry, int, int]]:
        """Each stem in the normalized token `norm`, as (entry, first, end):
        a half-open range of its characters. Stems do not overlap; read from
        the left, the longest stem at a place is the one taken."""
        if norm in self._allowlist:
            return []
        found = []
        at = 0
        while at < len(norm):
            entry = next(
                (e for e in self._stems if norm.startswith(e.tokens[0], at)), None
            )
            if entry is None:
                at += 1
                continue
            end = at + len(entry.tokens[0])
            found.append((entry, at, end))
            at = end
        return found


def find_spans(words: Sequence[Word], wordlist: WordList) -> list[CensorSpan]:
    """Scan transcribed words and return the spans that should be bleeped."""
    norms = [normalize(w.text) for w in words]
    spans: list[CensorSpan] = []
    i = 0
    n = len(words)
    while i < n:
        entry, length = wordlist.match_at(norms, i)
        if entry is None:
            spans += [
                _stem_span(words[i], len(norms[i]), stem, first, end)
                for stem, first, end in wordlist.stems_in(norms[i])
            ]
            i += 1
            continue
        matched = words[i:i + length]
        spans.append(
            CensorSpan(
                start=matched[0].start,
                end=matched[-1].end,
                term=entry.term,
                source_text=" ".join(w.text for w in matched),
                confidence=min(w.confidence for w in matched),
            )
        )
        i += length
    return spans


def _stem_span(word: Word, norm_length: int, stem: Entry, first: int, end: int
               ) -> CensorSpan:
    """The span of a stem's letters, `first` to `end` of the word's normalized
    form; the whole word when its characters' times do not say where they are.
    """
    assert 0 <= first < end <= norm_length
    whole = CensorSpan(
        start=word.start, end=word.end, term=stem.term,
        source_text=word.text, confidence=word.confidence,
    )
    lowered = word.text.lower()
    # Lowercasing can change the length of a word outside ASCII; then the
    # normalized form's places are not the word's own.
    if not word.chars or len(lowered) != len(word.text):
        return whole
    leading = _LEADING_PUNCT.match(lowered)
    offset = leading.end() if leading else 0
    timed = [
        c for c in word.chars[offset + first:offset + end]
        if c.start is not None and c.end is not None
    ]
    if not timed:
        return whole
    return CensorSpan(
        start=min(c.start for c in timed), end=max(c.end for c in timed),
        term=stem.term, source_text=word.text, confidence=word.confidence,
        start_inside_word=first > 0, end_inside_word=end < norm_length,
    )
