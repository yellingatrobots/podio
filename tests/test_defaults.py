"""The defaults podio ships with — the wordlist and the rigs — must resolve
from the installed package, not from a source checkout. podio runs from an
episode directory, and once installed there is no repo above it to find.
"""

import tomllib
from pathlib import Path

from podio import cli
from podio.rigs import Rigs
from podio.stages import build_stage

PACKAGE = Path(cli.__file__).resolve().parent
#: The rigs podio ships and no other.
SHIPPED = Rigs((cli.RIGS,))


def shipped_rig(name: str) -> dict:
    return tomllib.loads(SHIPPED.find(name).read_text())


def test_shipped_wordlist_is_package_data():
    assert PACKAGE in cli.WORDLIST.parents
    assert cli.WORDLIST.is_file()


def test_shipped_rigs_are_package_data():
    assert PACKAGE in cli.RIGS.parents
    assert list(cli.RIGS.glob("*.toml"))


def test_the_default_rig_is_neutral():
    """No audio delay, since no camera is known, and no setting moved from
    the value its stage has by itself. What it does say is which stages run."""
    rig = shipped_rig("default")
    assert "audio_delay_frames" not in rig
    running = []
    for spec in rig["stage"]:
        stage = build_stage(spec)
        assert stage == build_stage({"name": spec["name"], "enabled": stage.enabled})
        running += [spec["name"]] if stage.enabled else []
    assert running == ["highpass", "compressor", "deesser"]


def test_the_shipped_wordlist_bleeps_stems_and_keeps_the_lookalikes():
    from podio.manifest import Word
    from podio.wordlist import WordList, find_spans

    shipped = WordList.from_file(cli.WORDLIST)

    def terms_found(*texts):
        words = [Word(t, float(i), i + 0.5) for i, t in enumerate(texts)]
        return [span.term for span in find_spans(words, shipped)]

    # Every form the list named one by one before it had stems.
    for form in ("dipshit", "dipshits", "fuck", "fucks", "fucking", "fucked",
                 "fucker", "fuckers", "motherfucker", "motherfuckers",
                 "motherfucked", "motherfucking", "shit", "shits", "shit's",
                 "shitbird", "shitting", "shitty", "bullshit"):
        assert terms_found(form) in (["fuck"], ["shit"]), form
    assert terms_found("cunt", "cocksucker", "Assholes!") == [
        "cunt", "cocksucker", "assholes",
    ]
    assert terms_found("class", "assassin", "cockpit", "shiitake", "shitake",
                       "mishit", "Scunthorpe", "peacock") == []
