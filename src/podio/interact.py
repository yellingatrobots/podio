"""Tune at the keys: a report shown to a person, and a key turned into a step.

Nothing is decided here. Each key of a menu names a step of `tune`, and what
comes back from the step is shown. So a session at the keys can be gone on
with by single steps, and the other way round.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import tune
from .levers import COMPLAINTS, LEVERS
from .profile import REFERENCE_ESS_DB, REFERENCE_SPREAD_DB, REFERENCE_TONE
from .session import FIRST, SAME_PICK, SECOND

Ask = Callable[[str], str]
Say = Callable[[str], None]

#: What a key can do that is not a step: go to the end of the session, and
#: leave it as it is, to go on with later.
FINISH, STOP = "finish", "stop"
#: How often a person is asked again for what they hear, when what they
#: said was not understood.
MOST_ASKED = 3


@dataclass(frozen=True)
class Key:
    """One key of a menu: what it says it does, and the step that does it."""

    key: str
    says: str
    step: str
    #: The value the step takes, from the report on the screen and, where
    #: the person has more to say, from them.
    value: Callable[[dict[str, Any], Ask], str | None] = lambda report, ask: None


def _answer(pick: str) -> Callable[[dict[str, Any], Ask], str]:
    return lambda report, ask: pick


_LEVER = Key(
    "l", "another lever", "lever",
    lambda report, ask: ask(f"which lever? ({', '.join(LEVERS)}): ").strip(),
)
_UNDO = Key("u", "undo", "undo")
_FINISH = Key("f", "finish", FINISH)
_STOP = Key("q", "stop, and go on later", STOP)

#: The keys there are, by what is on the screen: a pair, the next lever to
#: go on with, or the end of the session.
MENUS: dict[str, tuple[Key, ...]] = {
    "pair": (
        Key("1", "the first is better", "answer", _answer(FIRST)),
        Key("2", "the second is better", "answer", _answer(SECOND)),
        Key("s", "cannot tell", "answer", _answer(SAME_PICK)),
        Key("r", "hear them again", "play"),
        _UNDO, _LEVER, _FINISH, _STOP,
    ),
    "choosing": (
        Key("", "go on with the next lever", "lever",
            lambda report, ask: report["suggested"][0]),
        _LEVER, _UNDO, _FINISH, _STOP,
    ),
    "end": (
        Key("a", "accept: write it to audio.toml", "accept"),
        Key("d", "discard it", "discard"),
        _LEVER, _UNDO, _STOP,
    ),
}


def _level(value: float | None, unit: str = "dB") -> str:
    return "not measured" if value is None else f"{value:.1f} {unit}"


def measured(begun: tune.Begun) -> str:
    """One screen of what a take measures as, and the words to say what is
    heard in it."""
    profile = begun.profile
    room = profile.floor_db if profile.room_db is None else profile.room_db
    tone = ", ".join(
        f"{band} {profile.tone[band] - reference:+.1f}"
        for band, reference in REFERENCE_TONE.items()
    )
    levels = (
        f"  speech {_level(profile.speech_db)}, {profile.speech_db - room:.1f} dB "
        f"over the room; noise floor {_level(profile.floor_db)}"
    )
    peaks = (
        f"  softest speech {_level(profile.soft_db)}; true peak "
        f"{profile.true_peak_db:+.1f} dBTP{' (clipped)' if profile.clipped else ''}"
    )
    voice = (
        f"  the \"s\" {profile.ess_db - REFERENCE_ESS_DB:+.1f} dB from that of the "
        f"reference voices; loud phrases {_level(profile.spread_db)} over quiet "
        f"ones (theirs {REFERENCE_SPREAD_DB:g})"
    )
    width = max(len(word) for word in COMPLAINTS)
    return "\n".join([
        f"{begun.media.name}: the take {begun.take.name}, on the rig {begun.take.rig}",
        levels,
        peaks,
        voice,
        f"  tone, in dB from the reference voices: {tone}",
        "",
        "What do you hear in it? One word or more, with commas between them:",
        *(f"  {word:{width}}  {complaint.heard}" for word, complaint in COMPLAINTS.items()),
    ])


def _opened(report: dict[str, Any]) -> list[str]:
    """What is said once, when a session is opened or gone on with."""
    lines = []
    if report["proposed"]:
        lines += ["set from the measures:", *(f"  {why}" for why in report["proposed"])]
    lines += [f"! {warning}" for warning in report["warnings"]]
    return lines


def _screen(report: dict[str, Any], menu: str) -> str:
    """Where the session stands, for a person."""
    lines = [""]
    told = report.get("told")
    if told:
        shown = LEVERS[told["lever"]].shown
        lines.append(
            f"{told['lever']}: the first was {shown(told['first'])}, the second "
            f"{shown(told['second'])}. Kept: {shown(told['kept'])}"
        )
    if menu == "end":
        lines += [f"note: {note}" for note in report["notes"]]
        lines += ["the changes so far:", *(
            f"  {change}" for change in report["changes"] or ["none"]
        )]
        lines.append(f"as audio.toml would have them: {report['candidate']}")
    elif menu == "pair":
        lever = report["lever"]
        low, high = lever["between"]
        what = (
            "the value found against the value it had"
            if report["state"] == "confirming" else "two values"
        )
        shown = LEVERS[lever["name"]].shown
        pair = (
            f"  pair {report['answers'] + 1}, {what}: {shown(low)} and "
            f"{shown(high)}, in an order that is not told"
        )
        lines += [
            f"{lever['name']}: {lever['purpose']}",
            f"  too strong: {lever['harm']}",
            pair,
        ]
    else:
        lines += [f"note: {note}" for note in report["notes"]]
        name = report["suggested"][0]
        lines.append(f"next: {name}: {LEVERS[name].purpose}")
    return "\n".join(lines)


def _prompt(keys: tuple[Key, ...]) -> str:
    return "  ".join(f"[{key.key or 'Enter'}] {key.says}" for key in keys) + "\n> "


def _ended(report: dict[str, Any]) -> str:
    if report["state"] == "discarded":
        return "discarded: audio.toml is as it was"
    lines = [f"wrote {report['wrote']}" if report["wrote"] else
             "audio.toml says this already, and is as it was"]
    if report["backup"]:
        lines.append(f"the file as it was: {report['backup']}")
    if report["rig_written"]:
        lines.append(f"wrote the rig {report['rig_written']}")
    return "\n".join(lines)


def _step(
    name: str, media: Path, options: tune.Options, value: str | None
) -> dict[str, Any]:
    """Take one step, and play the pair it leads to."""
    report = tune.step(name, media, options, value)
    if name != "play" and report.get("pair"):
        report = tune.step("play", media, options)
    return report


def _open(media: Path, options: tune.Options, ask: Ask, say: Say) -> dict[str, Any]:
    """Go on with the session of `media`, or measure it and start one."""
    if (tune.workspace(media) / tune.SESSION).exists():
        say(f"going on with the session of {media.name}")
        return _step("status", media, options, None)
    say(f"measuring {media.name}")
    begun = tune.begin(media, options)
    say(measured(begun))
    for asked in range(MOST_ASKED):
        try:
            # No pair yet: a session opens with a lever to choose.
            return tune.started(begun, ask("> "), options)
        except ValueError as error:
            if asked + 1 == MOST_ASKED:
                raise
            say(f"error: {error}")
    raise AssertionError("asked and neither started nor refused")


def interact(media: Path, options: tune.Options, ask: Ask, say: Say) -> int:
    """Tune the take `media` with a person: `ask` shows a prompt and gives
    the line they type, `say` shows a line.

    Stops when the session is accepted or discarded, when the person says
    so, or when there is no more to read from them. A session that is
    stopped stays, and the next run goes on with it.
    """
    later = f"stopped: go on later with 'podio tune {media}'"
    try:
        report = _open(media, options, ask, say)
        say("\n".join(_opened(report)))
        finishing = False
        while report["state"] not in ("accepted", "discarded"):
            menu = (
                "end" if finishing or report["state"] == "finished"
                else "pair" if report["pair"] else "choosing"
            )
            say(_screen(report, menu))
            typed = ask(_prompt(MENUS[menu])).strip().lower()
            key = next((key for key in MENUS[menu] if key.key == typed), None)
            if key is None:
                say(f"no key {typed!r} here")
            elif key.step == STOP:
                say(later)
                return 0
            elif key.step == FINISH:
                finishing = True
            else:
                try:
                    report = _step(key.step, media, options, key.value(report, ask))
                    finishing = False
                except ValueError as error:
                    # What a person can put right at the keys: a lever that
                    # is not one, nothing to undo. Said, and asked again.
                    say(f"error: {error}")
        say(_ended(report))
        return 0
    except EOFError:
        say(later)
        return 0
