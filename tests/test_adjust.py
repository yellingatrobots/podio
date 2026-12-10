import pytest

from podio.adjust import adjust_spans
from podio.manifest import CensorSpan


def span(start, end, term="fuck"):
    return CensorSpan(
        start=start, end=end, term=term, source_text=term, confidence=1.0,
    )


def test_inset_shrinks_span_inward_on_each_edge():
    [out] = adjust_spans([span(1.0, 1.5)], inset=0.1)
    assert out.start == 1.1
    assert out.end == 1.4


def test_span_that_collapses_to_zero_or_less_is_dropped():
    # 40ms span, 30ms inset per edge -> would be -20ms wide, so drop it.
    assert adjust_spans([span(1.0, 1.04)], inset=0.03) == []


def test_overlapping_spans_merge_into_one_covering_both():
    out = adjust_spans([span(1.0, 2.0), span(1.5, 2.5)], inset=0.0)
    assert len(out) == 1
    assert out[0].start == 1.0
    assert out[0].end == 2.5


def test_non_overlapping_spans_are_kept_separate():
    out = adjust_spans([span(1.0, 2.0), span(3.0, 4.0)], inset=0.0)
    assert len(out) == 2


def test_merged_span_joins_both_words_and_takes_min_confidence():
    a = CensorSpan(1.0, 2.0, term="fuck", source_text="Fucking", confidence=0.9)
    b = CensorSpan(1.5, 2.5, term="shit", source_text="shit", confidence=0.6)
    [out] = adjust_spans([a, b], inset=0.0)
    assert out.term == "fuck shit"
    assert out.source_text == "Fucking shit"
    assert out.confidence == 0.6


def test_spans_that_touch_merge_so_the_tone_does_not_restart_between_them():
    out = adjust_spans([span(1.0, 2.0), span(2.0, 3.0)], inset=0.0)
    assert [(s.start, s.end) for s in out] == [(1.0, 3.0)]


def test_adjusted_spans_are_in_order_and_never_overlap_or_touch():
    """Property, over seeded random spans: whatever comes in, what goes out is
    sorted, disjoint, and covers exactly the frames the inset spans covered."""
    import itertools
    import random

    rng = random.Random(1234)
    for _ in range(300):
        spans = []
        for _ in range(rng.randrange(0, 9)):
            start = rng.randrange(0, 400) / 10
            spans.append(span(start, start + rng.randrange(0, 60) / 10))
        inset = rng.choice([0.0, 0.05, 0.3])

        out = adjust_spans(spans, inset=inset)

        assert all(s.start < s.end for s in out)
        assert all(a.end < b.start for a, b in itertools.pairwise(out))
        ticks = [t / 20 for t in range(0, 1000)]
        kept = [(s.start + inset, s.end - inset) for s in spans
                if s.end - inset > s.start + inset]
        for tick in ticks:
            before = any(a <= tick <= b for a, b in kept)
            after = any(s.start <= tick <= s.end for s in out)
            assert before == after


def inside(start, end, *, start_inside=False, end_inside=False):
    return CensorSpan(
        start=start, end=end, term="shit", source_text="shitbird",
        confidence=1.0, start_inside_word=start_inside, end_inside_word=end_inside,
    )


def test_an_edge_inside_a_word_is_not_inset():
    """Moving it in would let the end of the stem through, before 'bird'."""
    [out] = adjust_spans([inside(1.0, 1.4, end_inside=True)], inset=0.1)
    assert (out.start, out.end) == pytest.approx((1.1, 1.4))
    [out] = adjust_spans([inside(1.0, 1.4, start_inside=True)], inset=0.1)
    assert (out.start, out.end) == pytest.approx((1.0, 1.3))


def test_merged_spans_keep_the_outer_edges_kinds():
    [out] = adjust_spans(
        [inside(1.0, 1.4, end_inside=True), inside(1.4, 1.8, start_inside=True)],
        inset=0.0,
    )
    assert (out.start, out.end) == (1.0, 1.8)
    assert (out.start_inside_word, out.end_inside_word) == (False, False)
