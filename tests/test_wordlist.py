import pytest

from podio import cli
from podio.manifest import Word
from podio.wordlist import WordList, find_spans

WL = WordList.from_dict(
    {
        "allowlist": ["class", "assassin"],
        "terms": ["fuck", "damn", "son of a bitch"],
    }
)


def words(*texts):
    """Build a word sequence with simple 1-second slots."""
    return [Word(text=t, start=float(i), end=i + 0.5) for i, t in enumerate(texts)]


def test_detects_exact_word():
    spans = find_spans(words("hello", "fuck", "world"), WL)
    assert len(spans) == 1
    assert spans[0].term == "fuck"
    assert spans[0].start == 1.0
    assert spans[0].end == 1.5


def test_match_is_case_and_punctuation_insensitive():
    spans = find_spans(words("Damn!"), WL)
    assert len(spans) == 1
    assert spans[0].term == "damn"
    assert spans[0].source_text == "Damn!"  # preserves what was said


def test_ignores_whole_word_lookalikes_scunthorpe():
    # "class" contains "ass"-like fragments; substring matching would bleep it.
    spans = find_spans(words("the", "class", "assassin"), WL)
    assert spans == []


def test_detects_multiword_phrase():
    ws = words("you", "son", "of", "a", "bitch")
    spans = find_spans(ws, WL)
    assert len(spans) == 1
    assert spans[0].term == "son of a bitch"
    assert spans[0].start == 1.0          # "son"
    assert spans[0].end == ws[-1].end     # "bitch"


def test_allowlist_blocks_a_listed_term():
    wl = WordList.from_dict(
        {"allowlist": ["damn"], "terms": ["damn"]}
    )
    assert find_spans(words("oh", "damn"), wl) == []


def test_confidence_is_the_minimum_across_matched_words():
    ws = [Word("son", 1.0, 1.5, 0.9), Word("of", 2.0, 2.5, 0.4),
          Word("a", 3.0, 3.5, 0.8), Word("bitch", 4.0, 4.5, 0.7)]
    spans = find_spans(ws, WL)
    assert spans[0].confidence == 0.4


def test_the_shipped_wordlist_loads_and_respects_its_allowlist():
    wordlist = WordList.from_file(cli.WORDLIST)

    assert [s.term for s in find_spans(words("oh", "shit"), wordlist)] == ["shit"]
    assert find_spans(words("the", "class", "cockpit"), wordlist) == []


@pytest.mark.parametrize("form, term", [
    ("fucks", "fuck"), ("fuckers", "fuck"), ("motherfuckers", "fuck"),
    ("motherfucking", "fuck"), ("shitty", "shit"), ("bullshit", "shit"),
    ("assholes", "assholes"),
])
def test_the_shipped_wordlist_has_the_other_forms_of_its_words(form, term):
    """A stem finds every form of its word; a whole term only the forms listed."""
    wordlist = WordList.from_file(cli.WORDLIST)
    assert [s.term for s in find_spans(words("oh", form.capitalize() + ","), wordlist)] == [term]


# A wordlist that loads but censors something other than what was written is
# worse than one that does not load: prep reports "0 spans" and looks done.


@pytest.mark.parametrize("data, complaint", [
    ({"term": ["fuck"]}, "unknown setting term"),
    ({"allowlist": ["class"]}, "no terms"),
    ({"terms": "fuck"}, "terms must be a list"),
    ({"terms": ["fuck", 7]}, "terms must be a list"),
    ({"terms": ["!!!"]}, "no letters"),
    ({"terms": [""]}, "no letters"),
    ({"terms": ["son of a -"]}, "no letters"),
    ({"terms": ["fuck"], "allowlist": "class"}, "allowlist must be a list"),
    ({"terms": ["fuck"], "allowlist": ["..."]}, "no letters"),
])
def test_a_wordlist_that_would_not_censor_what_it_says_is_refused(data, complaint):
    with pytest.raises(ValueError, match=complaint):
        WordList.from_dict(data)


def test_an_empty_list_of_terms_is_a_wordlist_that_censors_nothing():
    assert find_spans(words("oh", "fuck"), WordList.from_dict({"terms": []})) == []


def test_a_wordlist_file_that_cannot_be_read_as_one_names_the_file(tmp_path):
    path = tmp_path / "words.toml"
    with pytest.raises(ValueError, match="no wordlist at .*words.toml"):
        WordList.from_file(path)
    path.write_text('term = ["fuck"]\n')
    with pytest.raises(ValueError, match="words.toml: unknown setting term"):
        WordList.from_file(path)
    path.write_text("terms = [\n")
    with pytest.raises(ValueError, match="words.toml: "):
        WordList.from_file(path)


# Stems: matched inside a word, and only their letters are bleeped.

from podio.manifest import Char  # noqa: E402

STEMS = WordList.from_dict({
    "allowlist": ["shitake"],
    "terms": ["shitbird", "son of a bitch"],
    "stems": ["shit", "bitch"],
})


def timed(text: str, start: float, step: float = 0.1) -> Word:
    """A word whose every character is `step` seconds long."""
    chars = tuple(
        Char(c, round(start + i * step, 3), round(start + (i + 1) * step, 3))
        for i, c in enumerate(text)
    )
    return Word(text=text, start=start, end=chars[-1].end, chars=chars)


def test_a_stem_at_the_start_bleeps_only_its_letters():
    [span] = find_spans([timed("shitbird", 2.0)], STEMS)
    assert (span.start, span.end) == (2.0, 2.4)
    assert span.term == "shit"
    assert span.source_text == "shitbird"
    assert (span.start_inside_word, span.end_inside_word) == (False, True)


def test_a_stem_at_the_end_bleeps_only_its_letters():
    [span] = find_spans([timed("bullshit", 0.0)], STEMS)
    assert (span.start, span.end) == (0.4, 0.8)
    assert (span.start_inside_word, span.end_inside_word) == (True, False)


def test_punctuation_around_the_word_does_not_move_the_stem():
    [span] = find_spans([timed("Shitbird!", 0.0)], STEMS)
    assert (span.start, span.end) == (0.0, 0.4)


def test_a_stem_twice_in_a_word_is_two_spans():
    spans = find_spans([timed("shitshit", 0.0)], STEMS)
    assert [(s.start, s.end) for s in spans] == [(0.0, 0.4), (0.4, 0.8)]


def test_a_word_that_is_only_the_stem_is_bleeped_whole():
    [span] = find_spans([timed("Shit.", 1.0)], STEMS)
    assert (span.start, span.end) == (1.0, 1.4)
    assert (span.start_inside_word, span.end_inside_word) == (False, False)


def test_a_word_with_no_character_times_is_bleeped_whole():
    """Too much is bleeped rather than too little."""
    [span] = find_spans([Word("shitbird", 2.0, 2.8)], STEMS)
    assert (span.start, span.end) == (2.0, 2.8)
    assert (span.start_inside_word, span.end_inside_word) == (False, False)


def test_untimed_characters_in_the_stem_take_their_times_from_the_rest():
    word = timed("shitbird", 0.0)
    chars = list(word.chars)
    chars[3] = Char("t", None, None)
    [span] = find_spans([Word(word.text, word.start, word.end, chars=tuple(chars))],
                        STEMS)
    assert (span.start, span.end) == (0.0, 0.3)


def test_a_stem_with_no_timed_character_bleeps_the_whole_word():
    word = Word("shitbird", 2.0, 2.8,
                chars=tuple(Char(c, None, None) for c in "shitbird"))
    [span] = find_spans([word], STEMS)
    assert (span.start, span.end) == (2.0, 2.8)


def test_the_allowlist_keeps_a_word_that_holds_a_stem():
    assert find_spans([timed("shitake", 0.0)], STEMS) == []


def test_a_phrase_wins_over_a_stem_inside_it():
    ws = [timed(w, float(i)) for i, w in enumerate(["son", "of", "a", "bitch"])]
    [span] = find_spans(ws, STEMS)
    assert span.term == "son of a bitch"


def test_a_stem_wins_over_a_whole_term_it_is_part_of():
    [span] = find_spans([timed("shitbird", 0.0)], STEMS)
    assert span.term == "shit"


def test_no_stem_no_substring_match():
    assert find_spans([timed("shitbird", 0.0)],
                      WordList.from_dict({"terms": ["shit"]})) == []


@pytest.mark.parametrize("stems, complaint", [
    (["two words"], "one word"),
    (["!!"], "no letters or digits"),
    ("shit", "list of words"),
])
def test_a_stem_that_is_not_one_word_is_refused(stems, complaint):
    with pytest.raises(ValueError, match=complaint):
        WordList.from_dict({"terms": [], "stems": stems})
