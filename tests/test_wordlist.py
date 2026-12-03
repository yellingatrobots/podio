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


@pytest.mark.parametrize("form", [
    "fucks", "fuckers", "motherfuckers", "motherfucking", "assholes", "shitty",
    "bullshit",
])
def test_the_shipped_wordlist_has_the_other_forms_of_its_words(form):
    """Whole-word matching finds only the forms that are listed."""
    wordlist = WordList.from_file(cli.WORDLIST)
    assert [s.term for s in find_spans(words("oh", form.capitalize() + ","), wordlist)] == [form]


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
