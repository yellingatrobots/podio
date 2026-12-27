"""What a take was set to, written to audio.toml and as a rig."""

import tomllib
from pathlib import Path

import pytest

import podio
from podio.config import load_take, rig_chain
from podio.episode import rig_path as path_of_rig
from podio.episode import write_rig, write_take
from podio.levers import LEVERS
from podio.rigs import Rigs
from podio.stages import build_stage

SHIPPED = Rigs((Path(podio.__file__).parent / "data" / "rigs",))
JOSH = rig_chain(SHIPPED, "josh")
DEFAULT = rig_chain(SHIPPED, "default")

#: An audio.toml as a person keeps one: comments, two takes, their own order.
HAND_WRITTEN = """\
# Episode 31. Recorded in the hotel, the fan was on.

[censor]
wordlist = "words.toml"   # ours, not the shipped one

# Foz was on the DJI this time.
[takes.foz]
rig = "foz_dji"

[takes.foz.compressor]
ratio = 4   # he was loud

# Josh: the camera was the old one.
[takes.josh]
rig = "josh"
audio_delay_frames = 2

[takes.josh.censor]
wordlist = "josh_words.toml"

[takes.josh.gate]
enabled = true   # the fan
threshold_db = "floor+9"

# The guest. Nothing to set yet.
[takes.guest]
rig = "default"
"""


def tuned(chain: list[dict]) -> list[dict]:
    """A chain as a session leaves one: a gate, a band, another ratio."""
    chain = LEVERS["gate_depth"].write(chain, -15.0)
    chain = LEVERS["gate_threshold"].write(chain, 15.0)
    chain = LEVERS["mud"].write(chain, -3.0)
    return LEVERS["compression"].write(chain, 4.0)


def stages(chain: list[dict]) -> list:
    return [build_stage(spec) for spec in chain]


@pytest.fixture
def episode(tmp_path):
    (tmp_path / "audio.toml").write_text(HAND_WRITTEN)
    (tmp_path / "josh.wav").write_bytes(b"")
    (tmp_path / "words.toml").write_text("")
    return tmp_path


def test_only_the_lines_of_the_take_change_and_the_rest_is_byte_for_byte(episode):
    write_take(episode, "josh", "josh", JOSH, tuned(JOSH))

    assert (episode / "audio.toml").read_text() == """\
# Episode 31. Recorded in the hotel, the fan was on.

[censor]
wordlist = "words.toml"   # ours, not the shipped one

# Foz was on the DJI this time.
[takes.foz]
rig = "foz_dji"

[takes.foz.compressor]
ratio = 4   # he was loud

# Josh: the camera was the old one.
[takes.josh]
rig = "josh"
audio_delay_frames = 2

[takes.josh.censor]
wordlist = "josh_words.toml"

[takes.josh.gate]
enabled = true
threshold_db = "floor+15"
range_db = -15

[takes.josh.eq]
enabled = true
bands = [{ f = 280, width = 1, gain_db = -3 }]

[takes.josh.compressor]
ratio = 4

# The guest. Nothing to set yet.
[takes.guest]
rig = "default"
"""


def test_the_file_as_it_was_is_kept_beside_the_new_one(episode):
    written = write_take(episode, "josh", "josh", JOSH, tuned(JOSH))

    assert written == episode / "audio.toml"
    assert (episode / "audio.toml.bak").read_text() == HAND_WRITTEN
    assert sorted(path.name for path in episode.iterdir()) == [
        "audio.toml", "audio.toml.bak", "josh.wav", "words.toml",
    ]


def test_prep_reads_the_file_to_exactly_the_chain_that_was_set(episode):
    chain = tuned(JOSH)

    write_take(episode, "josh", "josh", JOSH, chain)

    assert stages(load_take(episode / "josh.wav", SHIPPED).chain) == stages(chain)


def test_a_setting_of_the_old_table_that_the_chain_does_not_have_is_gone(episode):
    """The gate goes back to how the rig has it: its table is not written."""
    write_take(episode, "josh", "josh", JOSH, JOSH)

    table = tomllib.loads((episode / "audio.toml").read_text())["takes"]["josh"]
    assert table == {
        "rig": "josh", "audio_delay_frames": 2,
        "censor": {"wordlist": "josh_words.toml"},
    }


def test_a_take_the_file_does_not_have_yet_is_put_at_its_end(episode):
    write_take(episode, "alex", "default", DEFAULT, LEVERS["deess"].write(DEFAULT, 0.5))

    assert (episode / "audio.toml").read_text() == HAND_WRITTEN + (
        '\n[takes.alex]\nrig = "default"\n\n[takes.alex.deesser]\nintensity = 0.5\n'
    )


def test_the_template_of_podio_init_stays_and_the_take_comes_after_it(tmp_path):
    """Every line of it is a comment: it has no table of the take."""
    template = '# [takes.josh]\n# rig = "josh"\n\n# [takes.josh.gate]\n# enabled = false'
    (tmp_path / "audio.toml").write_text(template)

    write_take(tmp_path, "josh", "josh", JOSH, LEVERS["deess"].write(JOSH, 0.5))

    assert (tmp_path / "audio.toml").read_text() == (
        template + "\n\n[takes.josh.deesser]\nintensity = 0.5\n"
    )


def test_a_file_that_says_what_is_asked_already_is_left_alone(episode):
    write_take(episode, "josh", "josh", JOSH, tuned(JOSH))
    (episode / "audio.toml.bak").unlink()
    before = (episode / "audio.toml").read_bytes()

    assert write_take(episode, "josh", "josh", JOSH, tuned(JOSH)) is None

    assert (episode / "audio.toml").read_bytes() == before
    assert not (episode / "audio.toml.bak").exists()


def test_line_ends_and_bytes_of_the_other_lines_are_kept(tmp_path):
    other = '# caf\u00e9\r\n[takes.foz]\r\nrig = "foz"\r\n'
    (tmp_path / "audio.toml").write_bytes(other.encode())

    write_take(tmp_path, "josh", "josh", JOSH, LEVERS["deess"].write(JOSH, 0.5))

    assert (tmp_path / "audio.toml").read_bytes().startswith(other.encode())


def test_a_name_that_is_no_bare_key_is_written_and_found_in_quotes(tmp_path):
    name = "josh take 2"
    write_take(tmp_path, name, "josh", JOSH, LEVERS["deess"].write(JOSH, 0.5))
    assert '[takes."josh take 2"]\nrig = "josh"\n' in (tmp_path / "audio.toml").read_text()

    write_take(tmp_path, name, "josh", JOSH, LEVERS["deess"].write(JOSH, 0.25))

    text = (tmp_path / "audio.toml").read_text()
    assert text.count("[takes.") == 2
    assert '[takes."josh take 2".deesser]\nintensity = 0.25\n' in text
    assert tomllib.loads(text)["takes"][name]["deesser"] == {"intensity": 0.25}


@pytest.mark.parametrize("form", [
    'takes.josh = { rig = "josh", audio_delay_frames = 2 }\n',
    '[takes.josh.gate]\nenabled = true\n\n[takes]\njosh.audio_delay_frames = 2\n',
])
def test_a_take_not_written_as_tables_of_its_own_is_refused_and_nothing_written(
    tmp_path, form
):
    (tmp_path / "audio.toml").write_text(form)

    with pytest.raises(ValueError) as refused:
        write_take(tmp_path, "josh", "josh", JOSH, tuned(JOSH))

    assert "\n" not in str(refused.value)
    assert str(refused.value).startswith(
        f"{tmp_path / 'audio.toml'}: [takes.josh] is not written as tables of its own"
    )
    assert "has written nothing" in str(refused.value)
    assert (tmp_path / "audio.toml").read_text() == form
    assert sorted(path.name for path in tmp_path.iterdir()) == ["audio.toml"]


def test_the_inline_form_of_another_take_is_no_hindrance(tmp_path):
    other = 'takes.foz = { rig = "foz" }\n'
    (tmp_path / "audio.toml").write_text(other)

    write_take(tmp_path, "josh", "josh", JOSH, LEVERS["deess"].write(JOSH, 0.5))

    assert (tmp_path / "audio.toml").read_text().startswith(other)


def test_a_rig_is_written_with_every_stage_and_every_setting(tmp_path):
    chain = tuned(DEFAULT)

    written = write_rig(path_of_rig(tmp_path / "rigs", "alex", force=False),
                        chain, 3, "alex.wav")

    assert written == tmp_path / "rigs" / "alex.toml"
    rig = tomllib.loads(written.read_text())
    assert rig["audio_delay_frames"] == 3
    assert stages(rig["stage"]) == stages(chain)
    assert all(
        set(spec) == set(build_stage(spec).model_dump()) for spec in rig["stage"]
    )
    assert written.read_text().startswith(
        "# alex: a rig that podio tune wrote, from the take alex.wav.\n"
    )


def test_a_rig_has_a_plain_name(tmp_path):
    with pytest.raises(ValueError, match=r"^a rig is named with letters, digits"):
        path_of_rig(tmp_path, "../alex", force=False)
