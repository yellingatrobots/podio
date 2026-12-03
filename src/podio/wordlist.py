"""Profanity matching: load a configurable wordlist and find censor spans.

Whole-word / whole-phrase matching only, never substrings — that avoids the
Scunthorpe problem (bleeping "class", "assassin", "cockpit"). An allowlist
provides explicit exceptions.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .manifest import CensorSpan, Word
from .text import normalize


@dataclass(frozen=True)
class Entry:
    """One wordlist rule."""

    term: str                # canonical/display term
    tokens: Tuple[str, ...]  # normalized token(s); >1 means a phrase


WORDLIST_KEYS = {"terms", "allowlist"}


def _words(data: dict, key: str) -> List[str]:
    """The list of strings under `key`, empty when the key is not there."""
    words = data.get(key, [])
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ValueError(f"{key} must be a list of words in quotes")
    return words


def _tokens(term: str, key: str) -> Tuple[str, ...]:
    """A term as its normalized words. An empty token would match every
    stray dash the ASR hears, so a term that yields one is refused."""
    tokens = tuple(normalize(word) for word in term.split())
    if not tokens or "" in tokens:
        raise ValueError(f"{key}: {term!r} has a word with no letters or digits")
    return tokens


class WordList:
    """A loaded wordlist: exact terms, multi-word phrases, and an allowlist."""

    def __init__(self, exact: dict, phrases: List[Entry], allowlist: set):
        self._exact = exact                       # normalized token -> Entry
        # Longest phrases first so "son of a bitch" wins over any shorter overlap.
        self._phrases = sorted(phrases, key=lambda e: len(e.tokens), reverse=True)
        self._allowlist = allowlist               # set of normalized tokens

    @classmethod
    def from_dict(cls, data: dict) -> "WordList":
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
        phrases: List[Entry] = []
        for term in _words(data, "terms"):
            entry = Entry(term=term, tokens=_tokens(term, "terms"))
            if len(entry.tokens) > 1:
                phrases.append(entry)
            else:
                exact[entry.tokens[0]] = entry
        return cls(exact, phrases, allowlist)

    @classmethod
    def from_file(cls, path) -> "WordList":
        """The wordlist in the TOML file at `path`. Raises ValueError, naming
        the file, when it cannot be read as one."""
        try:
            with Path(path).open("rb") as f:
                return cls.from_dict(tomllib.load(f))
        except FileNotFoundError:
            raise ValueError(f"no wordlist at {path}") from None
        except ValueError as error:  # a TOML error is one too
            raise ValueError(f"{path}: {error}") from None

    def match_at(self, norms: Sequence[str], i: int) -> Tuple[Optional[Entry], int]:
        """Return (entry, length) for the longest match starting at index i.

        length is how many words the match consumes; (None, 0) means no match.
        Allowlisted tokens are never matched.
        """
        if norms[i] in self._allowlist:
            return None, 0

        for entry in self._phrases:
            k = len(entry.tokens)
            window = tuple(norms[i:i + k])
            if window == entry.tokens and not any(t in self._allowlist for t in window):
                return entry, k

        entry = self._exact.get(norms[i])
        if entry is not None:
            return entry, 1

        return None, 0


def find_spans(words: Sequence[Word], wordlist: WordList) -> List[CensorSpan]:
    """Scan transcribed words and return the spans that should be bleeped."""
    norms = [normalize(w.text) for w in words]
    spans: List[CensorSpan] = []
    i = 0
    n = len(words)
    while i < n:
        entry, length = wordlist.match_at(norms, i)
        if entry is None:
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
