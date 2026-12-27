"""A session of setting a chain by ear, from its events alone: no ffmpeg, and
no file but the text of one."""

import json
import random
import tomllib
from pathlib import Path

import pytest

import podio
from podio.levels import Measured
from podio.levers import LEVERS
from podio.profile import PURPOSES, REFERENCE_ESS_DB, REFERENCE_TONE, Profile
from podio.session import (
    MOST_ANSWERS,
    Answered,
    Choosing,
    Confirming,
    Finished,
    Heard,
    Picked,
    Session,
    from_json,
    replay,
    state,
    to_json,
)

#: The chain of the shipped rig `default`, with its gate on, so that every
#: lever can be set.
CHAIN = LEVERS["gate_depth"].write(
    tomllib.loads(
        (Path(podio.__file__).parent / "data" / "rigs" / "default.toml").read_text()
    )["stage"],
    -15.0,
)
MEASURED = Measured(floor_db=-64.0)
PROFILE = Profile(
    floor_db=-64.0, speech_db=-21.0, room_db=-64.0, soft_db=-49.0,
    true_peak_db=-3.0, tone=dict(REFERENCE_TONE), ess_db=REFERENCE_ESS_DB,
    spread_db=6.4, excerpts=dict.fromkeys(PURPOSES, (0.0, 8.0)),
)


def started(*words: str, seed: int = 1, chain=CHAIN) -> Session:
    return Session(PROFILE, chain, seed, (Heard(words),))


def values(session: Session, lever: str) -> tuple[float, float]:
    """The values of the lever in the pair, the one heard first first."""
    first, second = replay(session).pair
    return LEVERS[lever].read(first, MEASURED), LEVERS[lever].read(second, MEASURED)


def answered(session: Session, lever: str, favourite: float) -> Session:
    """`session` after a listener who likes the value nearer `favourite`
    better has answered every pair of the lever."""
    session = session.then(Picked(lever))
    for _ in range(MOST_ANSWERS):
        pair = replay(session).pair
        if pair is None:
            return session
        first, second = (LEVERS[lever].read(chain, MEASURED) for chain in pair)
        nearer = abs(first - favourite) < abs(second - favourite)
        session = session.then(Answered("first" if nearer else "second"))
    raise AssertionError(f"{lever} was not set in {MOST_ANSWERS} answers")


def pick(session: Session, lever: str, value: float) -> str:
    """The answer that picks `value` of the pair."""
    return "first" if values(session, lever)[0] == value else "second"


def test_cannot_tell_keeps_the_gentler_half():
    session = started("muddy").then(Picked("mud")).then(Answered("same"))

    assert (state(session).lo, state(session).hi) == (-2.0, 0.0)


def test_the_value_found_is_set_against_the_value_the_lever_had():
    """Two answers bring a search of 4 dB to the 1 dB of the lever."""
    session = started("muddy").then(Picked("mud"))
    for _ in range(2):
        session = session.then(Answered(pick(session, "mud", state(session).stronger)))

    assert state(session) == Confirming("mud", before=0.0, after=-3.5)
    assert sorted(values(session, "mud")) == [-3.5, 0.0]
    assert LEVERS["mud"].read(replay(session).chain, MEASURED) == 0.0


def test_the_new_value_is_set_when_it_is_liked_better_than_the_old():
    session = answered(started("muddy"), "mud", -4.0)

    assert LEVERS["mud"].read(replay(session).chain, MEASURED) == -3.5
    assert state(session) == Choosing(("box",))


def test_the_old_value_stays_when_it_is_liked_better_and_the_chain_is_as_it_was():
    session = started("muddy").then(Picked("mud"))
    for _ in range(2):
        session = session.then(Answered(pick(session, "mud", state(session).stronger)))

    session = session.then(Answered(pick(session, "mud", 0.0)))

    assert replay(session).chain == CHAIN
    assert state(session) == Choosing(("box",))


def test_a_search_that_comes_back_to_where_the_lever_was_asks_no_last_pair():
    """The ratio is 3: a listener who likes the value nearer 3 better comes
    back to it in three pairs, and there is no fourth."""
    session = started("uneven").then(Picked("compression"))
    for _ in range(3):
        nearer = min(values(session, "compression"), key=lambda value: abs(value - 3.0))
        session = session.then(Answered(pick(session, "compression", nearer)))

    assert state(session) == Finished()
    assert replay(session).answers == 3
    assert replay(session).chain == CHAIN


def test_the_search_finds_a_favourite_within_the_resolution_of_every_lever():
    """A favourite within the first search is found by it. One further off
    takes a second search, from where the first one left the lever."""
    for name, lever in LEVERS.items():
        half = (lever.high - lever.low) / 2
        for trial in range(200):
            chance = random.Random(f"{name}/{trial}")
            favourite = chance.uniform(lever.low, lever.high)
            start = lever.write(
                CHAIN, lever.snapped(chance.uniform(lever.low, lever.high))
            )
            session = Session(PROFILE, start, trial, (Heard(("nothing",)),))
            near = abs(favourite - lever.read(start, MEASURED)) <= half

            session = answered(session, name, favourite)
            once = lever.read(replay(session).chain, MEASURED)
            session = answered(session, name, favourite)
            twice = lever.read(replay(session).chain, MEASURED)

            assert abs(twice - favourite) <= lever.resolution, (name, favourite, twice)
            if near:
                assert abs(once - favourite) <= lever.resolution, (name, favourite, once)


def test_the_answer_sets_the_same_value_whichever_of_the_pair_was_heard_first():
    """Over many sessions each value of the first pair is heard first in
    some, and the answer for one value always keeps the half it is in."""
    heard_first = set()
    for seed in range(40):
        session = started("muddy", seed=seed).then(Picked("mud"))
        first, second = values(session, "mud")
        heard_first.add(first)

        stronger = "first" if first == -3.0 else "second"
        session = session.then(Answered(stronger))

        assert {first, second} == {-1.0, -3.0}
        assert (state(session).lo, state(session).hi) == (-4.0, -2.0)
        told = replay(session).told
        assert (told.lever, told.first, told.second, told.kept) == (
            "mud", first, second, -3.0
        )
    assert heard_first == {-1.0, -3.0}


def test_undo_gives_the_state_before_the_last_event():
    session = started("muddy", "uneven").then(Picked("mud"))
    befores = [replay(started("muddy", "uneven")), replay(session)]
    for _ in range(2):
        session = session.then(Answered(pick(session, "mud", state(session).stronger)))
        befores.append(replay(session))
    for event in (Answered(pick(session, "mud", -3.5)), Picked("compression"),
                  Answered("same")):
        session = session.then(event)
        befores.append(replay(session))
    assert len({str(before) for before in befores}) == len(befores)

    for before in reversed(befores[:-1]):
        session = session.undone()
        assert replay(session) == before


def test_what_was_heard_is_not_undone():
    with pytest.raises(ValueError, match=r"^nothing to undo: no lever was picked yet$"):
        started("muddy").undone()


def test_another_lever_can_be_picked_in_the_middle_of_a_search():
    """The lever that was left keeps the value it had."""
    session = started("muddy").then(Picked("mud")).then(Answered("first"))

    session = session.then(Picked("box"))

    assert state(session).lever == "box"
    assert replay(session).chain == CHAIN
    assert "mud" in state(answered(session, "box", -2.0)).suggested


def test_after_twelve_answers_the_session_is_finished_with_levers_left():
    session = started("muddy", "dull", "uneven", "harsh_s")
    for name in ("mud", "box", "presence"):
        session = answered(session, name, LEVERS[name].strong)
        assert isinstance(state(session), Choosing)
    session = session.then(Picked("air"))
    while replay(session).pair is not None:
        session = session.then(Answered("same"))

    assert replay(session).answers >= MOST_ANSWERS
    assert state(session) == Finished()


def test_a_lever_can_still_be_picked_by_hand_when_the_session_is_finished():
    session = answered(started("boxy"), "box", -3.0)
    assert state(session) == Finished()

    session = session.then(Picked("deess"))

    assert state(session).lever == "deess"


def test_a_word_with_no_lever_finishes_at_once_and_says_why():
    position = replay(started("echoey"))

    assert position.state == Finished()
    assert position.notes[0].startswith("echoey: no stage takes the echo")


@pytest.mark.parametrize(("events", "complaint"), [
    ((Answered("first"),), r"^there is no pair to answer: pick a lever first$"),
    ((Picked("treble"),), r"^no lever 'treble'; the levers are: gate_depth, .*deess$"),
])
def test_an_event_that_does_not_follow_is_refused_in_one_line(events, complaint):
    session = started("muddy")
    for event in events:
        session = session.then(event)

    with pytest.raises(ValueError, match=complaint):
        replay(session)


def test_a_lever_of_a_stage_that_is_off_is_refused_with_what_to_do():
    off = LEVERS["gate_depth"].write(CHAIN, 0.0)

    with pytest.raises(ValueError, match=r"the gate is off.*set gate_depth first"):
        replay(started("choppy", chain=off).then(Picked("gate_threshold")))


def test_a_session_is_read_back_from_its_text_as_it_was():
    session = answered(started("muddy", "uneven", seed=99), "mud", -3.0)
    session = session.then(Picked("compression")).then(Answered("same"))

    read, about = from_json(to_json(session, {"take": "josh"}))

    assert read == session
    assert about == {"take": "josh"}
    assert replay(read) == replay(session)


@pytest.mark.parametrize(("text", "complaint"), [
    ("not json", r"^not a session of podio tune"),
    (None, r"^it is of form 2, and this podio reads form 1$"),
])
def test_a_text_that_is_not_a_session_of_this_form_is_refused(text, complaint):
    if text is None:
        stored = json.loads(to_json(started("muddy"), {}))
        text = json.dumps({**stored, "version": 2})

    with pytest.raises(ValueError, match=complaint):
        from_json(text)
