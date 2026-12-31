"""podio tune, through the command: the steps of a session, the keys, the
auto pass, and what is written. Measured and rendered by the real ffmpeg; a
pair is "played" by the stand-in of conftest."""

import io
import json
import shutil
import subprocess
import tomllib
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from blood.judge.blackbox import main
from blood.judge.probes import RIGS, load_take, measure, probe, propose, stages

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)

SPEECH = Path(__file__).parent.parent / "test_audio" / "clean.m4a"
descriptions, COMPLAINTS = probe("glossary", None)
LEVERS = {item["name"]: SimpleNamespace(**item) for item in descriptions}


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    """The recorded speech, six times over: 32 seconds of it."""
    path = tmp_path_factory.mktemp("talk") / "talk.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-stream_loop", "5",
         "-i", str(SPEECH), "-ar", "48000", "-c:a", "pcm_s24le", str(path)],
        check=True,
    )
    return path


@pytest.fixture
def alex(talk, tmp_path):
    """A take with no rig of its name, in an episode of its own."""
    take = tmp_path / "episode" / "alex.wav"
    take.parent.mkdir()
    shutil.copy(talk, take)
    return take


@pytest.fixture
def josh(talk, tmp_path):
    """A take with a shipped rig of its name."""
    take = tmp_path / "episode" / "josh.wav"
    take.parent.mkdir(exist_ok=True)
    shutil.copy(talk, take)
    return take


@pytest.fixture(scope="module")
def muddy_episode(talk, tmp_path_factory):
    """An episode whose take alex has a session started on "muddy". Started
    once: a start measures the take, and that is the slow part of it."""
    take = tmp_path_factory.mktemp("muddy") / "alex.wav"
    shutil.copy(talk, take)
    # Made before the fixtures of any one test are: so the configuration
    # directory that is not the real one is set here too.
    with pytest.MonkeyPatch.context() as patch, redirect_stdout(io.StringIO()):
        patch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("xdg")))
        assert main(["tune", str(take), "start", "muddy", "--no-play"]) == 0
    return take.parent


@pytest.fixture
def started(alex, muddy_episode):
    """The take alex with a session started on "muddy": a copy of the one
    that was measured, each file as old as it was, so that the session knows
    its take again."""
    shutil.copytree(muddy_episode, alex.parent, dirs_exist_ok=True)


@pytest.fixture(scope="module")
def profile(muddy_episode):
    """What the recorded speech of `talk` measures as."""
    return SimpleNamespace(**session_of(muddy_episode / "alex.wav")["profile"])


@pytest.fixture
def step(capsys):
    """Run one step of a session as the command does, and give its report."""
    def run(take: Path, *argv: str, play: bool = False) -> dict:
        capsys.readouterr()
        status = main(["tune", str(take), *argv, *([] if play else ["--no-play"])])
        captured = capsys.readouterr()
        assert status == 0, captured.err
        return json.loads(captured.out)
    return run


def refused(capsys, *argv: str) -> str:
    """The one line of error of a command that is refused."""
    capsys.readouterr()
    assert main(["tune", *argv]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Traceback" not in captured.err
    (line,) = [line for line in captured.err.splitlines() if line.startswith("error: ")]
    return line


def stage_of(chain: list[dict], name: str) -> dict:
    """Every setting of one stage of a chain."""
    return next(s for s in stages(chain) if s["name"] == name)


def workspace(take):
    return take.parent / ".podio" / "tune" / take.stem


def session_of(take):
    return json.loads((workspace(take) / "session.json").read_text())


def replay(session):
    return probe("session", dict(source=json.dumps(session), undo=False))


def value(chain, lever, floor=-60.0):
    return probe("read", dict(chain=chain, lever=lever, floor=floor))


def test_undo_restores_every_position_and_session_round_trips(muddy_episode):
    session = session_of(muddy_episode / "alex.wav")
    chain = tomllib.loads((RIGS / "default.toml").read_text())["stage"]
    session.update(chain=chain, seed=99, about={"take": "josh"}, events=[{"heard": ["muddy", "uneven"]}])
    before = [replay(session)]

    def add(**event):
        session["events"].append(event)
        before.append(replay(session))

    add(lever="mud")
    for target in [-3.0, -3.5, -3.5]:
        first, second = [value(chain, "mud") for chain in before[-1]["pair"]]
        assert target in (first, second)
        add(answer="first" if first == target else "second")
    add(lever="compression")
    add(answer="same")
    assert len({str(p) for p in before}) == len(before)
    current = before[-1]
    assert json.loads(current["text"]) == session
    assert replay(json.loads(current["text"])) == current
    for expected in reversed(before[:-1]):
        current = probe("session", dict(source=current["text"], undo=True))
        assert current == expected


def lever_values(take: Path, name: str) -> tuple[float, float]:
    """The value of the lever in each of the pair, the one heard first first:
    what the report does not say."""
    session = session_of(take)
    first, second = replay(session)["pair"]
    floor = session["profile"]["floor_db"]
    return value(first, name, floor), value(second, name, floor)


def set_lever(step, take: Path, name: str, favourite: float) -> dict:
    """Pick the lever and answer each pair as a listener who likes the value
    nearer `favourite` better."""
    report = step(take, "lever", name)
    for _ in range(4):
        if report["pair"] is None:
            return report
        first, second = lever_values(take, name)
        nearer = abs(first - favourite) < abs(second - favourite)
        report = step(take, "answer", "first" if nearer else "second")
    assert report["pair"] is None
    return report


# The steps, one command each, as an agent sends them.


def test_start_measures_the_take_and_gives_the_levers_for_what_is_heard(alex, step):
    report = step(alex, "start", "muddy,uneven")

    assert (report["state"], report["heard"]) == ("choosing", ["muddy", "uneven"])
    assert report["suggested"] == ["mud", "box", "compression"]
    assert (report["take"], report["rig"], report["file"]) == (
        "alex", "default", str(alex)
    )
    assert report["next"] == ["lever NAME", "accept", "discard", "status"]
    assert (report["lever"], report["pair"], report["told"]) == (None, None, None)
    assert (report["answers"], report["answers_left"]) == (0, 12)
    assert set(report["measurements"]) >= {
        "floor_db", "speech_db", "room_db", "soft_db", "true_peak_db", "tone",
        "ess_db", "spread_db", "excerpts", "clipped", "reference",
    }


def test_a_take_with_settings_of_its_own_starts_from_those(josh, step):
    """They may have been set by ear: the measures do not put them back."""
    (josh.parent / "audio.toml").write_text(
        "[takes.josh.eq]\nenabled = true\n"
        "bands = [{ f = 280, width = 1, gain_db = 2 }]\n"
    )

    report = step(josh, "start", "muddy")

    chain = session_of(josh)["chain"]
    assert (report["proposed"], report["changes"]) == ([], [])
    assert stages(chain) == stages(load_take(josh).chain)
    assert value(chain, "mud") == 2.0


def test_a_clipped_take_is_warned_of_whether_it_has_settings_or_not(
    alex, tmp_path, step
):
    hot = tmp_path / "hot" / "josh.wav"
    hot.parent.mkdir()
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(alex),
         "-af", "volume=30dB", "-c:a", "pcm_s24le", str(hot)],
        check=True,
    )
    (hot.parent / "audio.toml").write_text("[takes.josh.deesser]\nintensity = 0.5\n")

    report = step(hot, "start", "nothing")

    assert report["proposed"] == []
    (warning,) = report["warnings"]
    assert warning.startswith("the take is clipped: its true peak is ")
    assert report["measurements"]["clipped"] is True


def test_a_lever_gives_a_pair_on_disk_matched_in_loudness(alex, started, step):
    report = step(alex, "lever", "mud")

    work = alex.parent / ".podio" / "tune" / "alex"
    assert report["state"] == "comparing"
    assert report["pair"]["first"] == str(work / "first.wav")
    assert report["pair"]["second"] == str(work / "second.wav")
    assert report["pair"]["excerpt"] == {
        "purpose": "typical", "start": report["measurements"]["excerpts"]["typical"][0],
        "seconds": 8.0,
    }
    first, second = measure(work / "first.wav"), measure(work / "second.wav")
    assert abs(first.integrated_lufs - second.integrated_lufs) <= 0.3
    assert report["pair"]["loudness_difference_lu"] <= 0.3
    assert (work / "first.wav").read_bytes() != (work / "second.wav").read_bytes()
    assert report["lever"]["name"] == "mud"
    assert report["lever"]["purpose"] == LEVERS["mud"].purpose
    assert report["lever"]["harm"] == LEVERS["mud"].harm
    assert report["next"][:5] == [
        "play", "answer first", "answer second", "answer same", "undo",
    ]


def test_which_of_a_pair_is_which_is_not_in_the_report_before_the_answer(
    alex, started, step
):
    """Two sessions that differ only in which value is heard first give the
    same report, and their files the other way round."""
    step(alex, "lever", "mud")
    session = session_of(alex)
    by_first: dict[float, dict] = {}
    files: dict[float, tuple[bytes, bytes]] = {}
    for seed in range(40):
        (workspace(alex) / "session.json").write_text(json.dumps(dict(session, seed=seed)))
        first, _ = lever_values(alex, "mud")
        if first in by_first:
            continue
        by_first[first] = step(alex, "status")
        files[first] = tuple(
            Path(by_first[first]["pair"][which]).read_bytes()
            for which in ("first", "second")
        )

    one, other = by_first
    assert one != other
    assert by_first[one] == by_first[other]
    assert files[one] == files[other][::-1]
    assert by_first[one]["lever"]["between"] == sorted(by_first)


HAND_WRITTEN = """\
# Episode 31, in the hotel.
[censor]
wordlist = "words.toml"   # ours

# Foz
[takes.foz]
rig = "foz_dji"

# Josh, on the old camera
[takes.josh]
audio_delay_frames = 2

[takes.josh.censor]
wordlist = "josh_words.toml"

[takes.josh.deesser]
intensity = 0.5   # he whistles

# The guest
[takes.guest]
rig = "default"
"""


def test_accept_changes_only_the_lines_of_the_take_and_prep_reads_exactly_its_chain(
    josh, step
):
    config = josh.parent / "audio.toml"
    config.write_text(HAND_WRITTEN)
    step(josh, "start", "boxy")
    set_lever(step, josh, "box", -8.0)
    chain = replay(session_of(josh))["chain"]
    # The lever was at 0 dB, and one search goes over half of it from there.
    box = value(chain, "box")
    assert box == -3.5
    # Nothing is written before accept.
    assert config.read_text() == HAND_WRITTEN
    assert not (josh.parent / "audio.toml.bak").exists()

    report = step(josh, "accept")

    before, _, after = HAND_WRITTEN.partition(
        '[takes.josh]\naudio_delay_frames = 2\n\n[takes.josh.censor]\n'
        'wordlist = "josh_words.toml"\n\n[takes.josh.deesser]\n'
        'intensity = 0.5   # he whistles\n'
    )
    assert config.read_text() == (
        before
        + '[takes.josh]\naudio_delay_frames = 2\n\n[takes.josh.censor]\n'
          'wordlist = "josh_words.toml"\n\n[takes.josh.eq]\nenabled = true\n'
          f'bands = [{{ f = 560, width = 1, gain_db = {box:g} }}]\n\n'
          '[takes.josh.deesser]\nintensity = 0.5\n'
        + after
    )
    assert report["backup"] == str(config) + ".bak"
    assert (josh.parent / "audio.toml.bak").read_text() == HAND_WRITTEN
    take = load_take(josh)
    assert (take.rig, take.delay) == ("josh", 2)
    assert Path(take.wordlist) == josh.parent / "josh_words.toml"
    assert stages(take.chain) == stages(chain)


def test_a_rig_that_is_there_stops_accept_before_anything_is_written(
    alex, started, step, capsys, no_user_config
):
    rig = no_user_config / "podio" / "rigs" / "alex.toml"
    rig.parent.mkdir(parents=True)
    rig.write_text('[[stage]]\nname = "highpass"\n')

    error = refused(capsys, str(alex), "accept", "--save-rig", "alex", "--rig", "default")

    assert error == f"error: the rig alex is already at {rig}; --force writes over it"
    assert not (alex.parent / "audio.toml").exists()
    assert rig.read_text() == '[[stage]]\nname = "highpass"\n'

    step(alex, "accept", "--save-rig", "alex", "--rig", "default", "--force")
    assert len(tomllib.loads(rig.read_text())["stage"]) == 7


def test_with_no_play_the_pair_is_rendered_and_nothing_is_played(
    alex, started, step, played
):
    step(alex, "lever", "mud")
    for path in workspace(alex).glob("*.wav"):
        path.unlink()

    report = step(alex, "play")

    assert Path(report["pair"]["first"]).exists()
    assert Path(report["pair"]["second"]).exists()
    assert not played.exists()


# What stops a step, in one line that says what to do.


def test_a_second_start_is_refused_while_a_session_is_open(alex, started, capsys):
    assert refused(capsys, str(alex), "start", "dull") == (
        f"error: a session of alex.wav is open: go on with 'podio tune {alex} "
        f"status', or end it with 'accept' or 'discard'"
    )


def test_a_step_with_no_session_says_how_to_start_one(alex, capsys):
    assert refused(capsys, str(alex), "status") == (
        f"error: no session of alex.wav is open: start one with 'podio tune "
        f"{alex} start WORDS'"
    )


def test_a_take_that_changed_since_the_session_started_is_refused(
    alex, started, step, capsys
):
    with alex.open("ab") as take:
        take.write(b"\0" * 6)

    assert refused(capsys, str(alex), "status") == (
        f"error: {alex} changed since the session of alex.wav started: end it "
        f"with 'podio tune {alex} discard', then start again"
    )
    step(alex, "discard")
    assert step(alex, "start", "muddy")["state"] == "choosing"


def test_an_audio_toml_that_changed_since_the_session_started_is_refused(
    alex, started, capsys
):
    (alex.parent / "audio.toml").write_text("# a note\n")

    error = refused(capsys, str(alex), "accept")

    assert error.startswith(f"error: {alex.parent / 'audio.toml'} changed since")
    assert (alex.parent / "audio.toml").read_text() == "# a note\n"


@pytest.mark.parametrize(("argv", "complaint"), [
    (("answer", "first"), "error: there is no pair to answer: pick a lever first"),
    (("play",), "error: there is no pair to play: pick a lever first"),
])
def test_a_step_that_cannot_be_taken_is_one_line_and_changes_nothing(
    alex, started, step, capsys, argv, complaint
):
    """One that the session refuses, and one that the step itself does."""
    before = step(alex, "status")

    assert refused(capsys, str(alex), *argv) == complaint

    assert step(alex, "status") == before


def test_a_file_that_is_not_there_and_a_step_that_is_not_one(tmp_path, capsys):
    assert refused(capsys, str(tmp_path / "gone.wav"), "start") == (
        f"error: no file at {tmp_path / 'gone.wav'}"
    )
    assert refused(capsys) == "error: name the take to tune: podio tune FILE"
    with pytest.raises(SystemExit):
        main(["tune", "a.wav", "restart"])


# The auto pass.


def test_auto_sets_up_a_take_with_no_rig_and_asks_nothing(
    alex, capsys, played, profile
):
    assert main(["tune", str(alex), "--auto"]) == 0

    captured = capsys.readouterr()
    config = alex.parent / "audio.toml"
    assert captured.out == f"wrote {config} ([takes.alex])\n"
    take = load_take(alex)
    proposal = propose(profile, tomllib.loads((RIGS / "default.toml").read_text())["stage"])
    assert take.rig == "default"
    assert stages(take.chain) == stages(proposal.chain)
    assert [line.removeprefix("alex   ") for line in captured.err.splitlines()] == (
        proposal.reasons
    )
    assert config.read_text().startswith('[takes.alex]\nrig = "default"\n')
    assert not (alex.parent / ".podio").exists()
    assert not played.exists()


def test_auto_replaces_the_settings_a_take_has_only_with_force(alex, capsys):
    config = alex.parent / "audio.toml"
    by_ear = '[takes.alex]\nrig = "default"\n\n[takes.alex.deesser]\nintensity = 0.9\n'
    config.write_text(by_ear)

    assert refused(capsys, str(alex), "--auto") == (
        f"error: alex.wav has settings of its own in {config}: go on from them "
        f"with 'podio tune {alex}', or measure it again and replace them with "
        f"--force"
    )
    assert config.read_text() == by_ear

    assert main(["tune", str(alex), "--auto", "--force"]) == 0
    assert stage_of(load_take(alex).chain, "deesser")["intensity"] != 0.9
    assert (alex.parent / "audio.toml.bak").read_text() == by_ear


@pytest.mark.parametrize("command", [["--auto"], ["start", "nothing", "--no-play"]])
def test_the_measures_leave_a_stage_that_the_rig_has_set(
    alex, tmp_path, capsys, command
):
    """A rig that was set by ear is used for the next episode. A measure that
    knows only two other voices does not undo it."""
    rigs = tmp_path / "rigs"
    shutil.copytree(RIGS, rigs)
    of_default = (rigs / "default.toml").read_text()
    (rigs / "alex.toml").write_text(of_default.replace(
        "enabled = false\nbands = []",
        "enabled = true\nbands = [{ f = 280, width = 1, gain_db = -4 }]",
    ).replace("intensity = 0.4", "intensity = 0.7"))
    rig = load_take(alex, rigs).chain

    assert main(["tune", str(alex), *command, "--rigs", str(rigs)]) == 0

    if command == ["--auto"]:
        chain = load_take(alex, rigs).chain
    else:
        chain = session_of(alex)["chain"]
    for kept in ("eq", "deesser"):
        assert stage_of(chain, kept) == stage_of(rig, kept)
    # What nobody has set is still set from the measures.
    assert stage_of(chain, "gate")["enabled"]


def test_auto_can_write_the_chain_as_a_rig_and_a_second_take_uses_it(
    alex, talk, capsys, no_user_config
):
    assert main(["tune", str(alex), "--auto", "--save-rig", "alex"]) == 0

    rig = no_user_config / "podio" / "rigs" / "alex.toml"
    assert f"wrote {rig}\n" in capsys.readouterr().out
    chain = load_take(alex).chain
    second = alex.parent.parent / "episode2" / "alex.wav"
    second.parent.mkdir()
    shutil.copy(talk, second)
    assert main(["debug", "clean", str(second), "--dry-run"]) == 0
    assert stages(load_take(second, rig.parent).chain) == stages(chain)
    # A session on the second take starts from the rig, and finds it set.
    assert main(["tune", str(second), "start", "nothing", "--no-play"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["rig"], report["proposed"], report["changes"]) == ("alex", [], [])


def test_a_rig_is_written_at_accept_and_asked_for_with_no_other_step(alex, capsys):
    """Said at another step it would be forgotten by the time of accept."""
    assert refused(capsys, str(alex), "start", "--save-rig", "alex") == (
        "error: --save-rig goes with accept or --auto: the step 'start' writes "
        "no rig"
    )
    assert not (alex.parent / ".podio").exists()


def test_prep_says_that_tune_can_set_up_a_rig_for_a_file_with_none(alex, capsys):
    assert main(["prep", str(alex), "--no-bleep"]) == 1

    error = capsys.readouterr().err
    assert "no rig 'alex' for alex.wav" in error
    assert f"or set one up for it with 'podio tune {alex}'" in error


# At the keys.


@pytest.fixture
def keys(monkeypatch, capsys):
    """Run podio tune with the lines a person types, and give what it shows."""
    def run(take: Path, *typed: str, play: bool = False) -> str:
        capsys.readouterr()
        monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{line}\n" for line in typed)))
        assert main(["tune", str(take), *([] if play else ["--no-play"])]) == 0
        return capsys.readouterr().out
    return run


def test_at_the_keys_a_take_is_measured_asked_about_compared_and_accepted(
    alex, keys, played
):
    """What is heard, Enter for the first lever, three answers to its pairs
    and one for the value found against the old one, finish, accept."""
    shown = keys(alex, "muddy", "", "1", "s", "2", "1", "f", "a", play=True)

    assert "alex.wav: the take alex, on the rig default" in shown
    assert "What do you hear in it?" in shown
    assert all(f"  {word}" in shown for word in COMPLAINTS)
    assert "set from the measures:" in shown
    assert "next: mud: " + LEVERS["mud"].purpose in shown
    assert shown.count("mud: " + LEVERS["mud"].purpose) >= 3
    assert "[1] the first is better  [2] the second is better  [s] cannot tell" in shown
    assert "mud: the first was " in shown
    assert "the changes so far:" in shown
    assert f"wrote {alex.parent / 'audio.toml'}" in shown
    assert load_take(alex).rig == "default"
    assert not (alex.parent / ".podio").exists()
    # Each pair was played once, the first and then the second.
    names = [Path(line.split()[-1]).name for line in played.read_text().splitlines()]
    assert names[:2] == ["first.wav", "second.wav"]
    assert len(names) >= 6 and names == ["first.wav", "second.wav"] * (len(names) // 2)


def test_a_session_stopped_at_the_keys_is_gone_on_with_at_the_keys_or_by_steps(
    alex, keys, step
):
    first = keys(alex, "muddy", "", "1", "q")
    assert f"stopped: go on later with 'podio tune {alex}'" in first
    assert not (alex.parent / "audio.toml").exists()
    stopped_at = step(alex, "status")
    assert (stopped_at["state"], stopped_at["answers"]) == ("comparing", 1)

    # No more lines to read, as with Ctrl-D: the session is kept then too.
    second = keys(alex, "u", "u")

    assert f"stopped: go on later with 'podio tune {alex}'" in second
    assert "going on with the session of alex.wav" in second
    assert "What do you hear" not in second
    assert step(alex, "status")["state"] == "choosing"


def test_a_key_that_is_not_one_and_a_lever_that_is_not_one_are_said_and_asked_again(
    alex, keys, step
):
    shown = keys(alex, "tinny", "boxy", "x", "l", "treble", "l", "deess", "r", "q")

    assert "error: no word 'tinny' for what is heard" in shown
    assert "no key 'x' here" in shown
    assert "error: no lever 'treble'" in shown
    assert "deess: " + LEVERS["deess"].purpose in shown
    report = step(alex, "status")
    assert (report["state"], report["lever"]["name"]) == ("comparing", "deess")


def test_at_the_keys_a_session_can_be_discarded(alex, keys):
    shown = keys(alex, "echoey,muddy", "", "f", "d")

    assert "note: echoey: no stage takes the echo of a room off a voice" in shown
    assert "discarded: audio.toml is as it was" in shown
    assert sorted(path.name for path in alex.parent.iterdir()) == ["alex.wav"]


# The guide for an agent.


def test_the_guide_names_every_lever_and_every_word_there_is(capsys):
    assert main(["tune", "--guide"]) == 0

    guide = capsys.readouterr().out
    for name, lever in LEVERS.items():
        assert f"`{name}`: {lever.purpose}" in guide
        assert lever.harm in guide
    for word, complaint in COMPLAINTS.items():
        assert f"`{word}`: {complaint}" in guide
    assert "{{" not in guide
