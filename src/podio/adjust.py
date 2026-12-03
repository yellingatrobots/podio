"""Adjust detected spans into a render-ready edit list.

Pure transformation of the ``find_spans`` output — no audio or models. Applies a
negative inset (shrinkage) so the onset of the first consonant and the tail of
the last word stay audible, then drops collapsed spans and merges the spans
that overlap or touch.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from .manifest import CensorSpan

#: Seconds each edge of a span moves inward, so that the first sound and the
#: last sound of the word stay audible.
INSET_SECONDS = 0.03


def adjust_spans(
    spans: Sequence[CensorSpan], inset: float = INSET_SECONDS
) -> list[CensorSpan]:
    """Inset each span, drop collapsed ones, and merge overlaps."""
    inset_spans: list[CensorSpan] = []
    for s in spans:
        start, end = s.start + inset, s.end - inset
        if end - start <= 0:
            continue  # collapsed to nothing after inset — drop it
        inset_spans.append(dataclasses.replace(s, start=start, end=end))
    return _merge_overlaps(inset_spans)


def _merge_overlaps(spans: list[CensorSpan]) -> list[CensorSpan]:
    """Merge spans that overlap or touch.

    Two spans that touch are one stretch of tone. Left apart, the tone would
    stop and start again from phase zero where they meet.
    """
    merged: list[CensorSpan] = []
    for s in sorted(spans, key=lambda s: s.start):
        prev = merged[-1] if merged else None
        if prev is not None and s.start <= prev.end:
            merged[-1] = dataclasses.replace(
                prev,
                end=max(prev.end, s.end),
                term=f"{prev.term} {s.term}",
                source_text=f"{prev.source_text} {s.source_text}",
                confidence=min(prev.confidence, s.confidence),
            )
        else:
            merged.append(s)
    return merged
