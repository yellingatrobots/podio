"""Tune: set the chain of one take, by measurement, by ear, or through an agent.

    NAME.wav ──▶ measure ──▶ a chain from the measures ──▶ pairs, by ear
             ──▶ [takes.NAME] in the audio.toml beside it

The work is a session, kept in `.podio/tune/NAME/` beside the take. Each
step here reads the session, adds one event to it or none, writes it back,
and says where it stands as one report. A person at the keys and an agent
that sends one step at a time take the same steps, so the two can never
come to differ: `interact.py` only shows a report and turns a key into a
step.

Nothing is written to audio.toml before `accept`.
"""

import hashlib
import math
import random
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import ffmpeg
from .autotune import Proposal, changes, propose, set_stages
from .config import EPISODE_CONFIG, Spec, Take, load_take, rig_chain
from .episode import BACKUP_SUFFIX, rig_path, take_section, write_rig, write_take
from .levels import Measured
from .levers import COMPLAINTS, LEVERS, NOTHING
from .pairs import FIRST, SECOND, render
from .profile import (
    REFERENCE_ESS_DB,
    REFERENCE_SPREAD_DB,
    REFERENCE_TONE,
    Profile,
    measure,
)
from .rigs import Rigs
from .session import (
    MOST_ANSWERS,
    PICKS,
    Answered,
    Choosing,
    Comparing,
    Confirming,
    Finished,
    Heard,
    Picked,
    Session,
    from_json,
    replay,
    to_json,
)
from .stages import build_stage, check_chain

#: The form of a report. Another number is another form.
VERSION = 1
#: The rig a take is set up from when it has none of its name.
DEFAULT_RIG = "default"
#: Where the sessions of the takes of a directory are kept, in it.
WORK = Path(".podio") / "tune"
SESSION = "session.json"
#: The lines the take would get in audio.toml now, for a person to read.
#: Written after each step, never read.
CANDIDATE = "candidate.toml"
DATA = Path(__file__).resolve().parent / "data"
GUIDE = DATA / "tune_guide.md"
#: The rig nobody has worked on: a stage that is not as it is here was set.
UNTOUCHED = Rigs((DATA / "rigs",))

#: What a report calls each state of a session, and the steps that can
#: follow in it.
_PAIR_STEPS = (
    "play", "answer first", "answer second", "answer same", "undo", "lever NAME",
    "accept", "discard", "status",
)
_OTHER_STEPS = ("lever NAME", "undo", "accept", "discard", "status")
STATES: dict[type, tuple[str, tuple[str, ...]]] = {
    Choosing: ("choosing", _OTHER_STEPS),
    Comparing: ("comparing", _PAIR_STEPS),
    Confirming: ("confirming", _PAIR_STEPS),
    Finished: ("finished", _OTHER_STEPS),
}


@dataclass(frozen=True)
class Options:
    """What the command line says of how a step is run."""

    rigs: Rigs
    #: The rig given by hand, over the take's own.
    rig: str | None
    rnnoise_models: Path
    #: Whether `play` plays the pair. It is rendered either way.
    play: bool = True
    #: The name to write the chain under as a rig when it is accepted, the
    #: directory for it, and whether one that is there is written over.
    save_rig: str | None = None
    rigs_directory: Path | None = None
    #: Also: whether `auto` replaces the settings a take has of its own.
    force: bool = False


@dataclass(frozen=True)
class Begun:
    """A take that was read and measured, with no session yet."""

    media: Path
    take: Take
    of_rig: list[Spec]
    profile: Profile

    def proposal(self, *, keep_set: bool = True) -> Proposal:
        """What the measures ask for. A stage that the rig has set is kept,
        unless not `keep_set`: a rig that was set by ear is there to be used
        again."""
        untouched = rig_chain(UNTOUCHED, DEFAULT_RIG)
        keep = set_stages(self.of_rig, untouched) if keep_set else frozenset()
        return propose(self.profile, self.take.chain, keep)


def workspace(media: Path) -> Path:
    """Where the session of the take `media` is kept."""
    return media.parent / WORK / media.stem


def _stages(chain: list[Spec]) -> list:
    return [build_stage(spec) for spec in chain]


def _mark(path: Path) -> dict[str, int]:
    """What tells a file that was changed from the one it was: a take is too
    long to read through at each step."""
    status = path.stat()
    return {"size": status.st_size, "mtime_ns": status.st_mtime_ns}


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _own_settings(take: Take, of_rig: list[Spec]) -> bool:
    """Whether audio.toml sets the chain of the take off that of its rig."""
    return _stages(take.chain) != _stages(of_rig)


def _read(media: Path, options: Options) -> tuple[Take, list[Spec]]:
    """The take `media` is, and the chain of its rig.

    A take with no rig of its name, and none named for it, is on the rig
    `default`: that is how a rig is set up for a new voice.
    """
    if not media.is_file():
        raise ValueError(f"no file at {media}")
    take = load_take(media, options.rigs, options.rig, unnamed=DEFAULT_RIG)
    check_chain(take.chain, options.rnnoise_models)
    return take, rig_chain(options.rigs, take.rig)


def begin(media: Path, options: Options) -> Begun:
    """Read the take `media` and measure it."""
    take, of_rig = _read(media, options)
    return Begun(media, take, of_rig, measure(take.source))


def measurements(profile: Profile) -> dict[str, Any]:
    """A profile as a report has it, with what it is set against. A level
    that is not a number, as that of a band with no sound in it, is null."""
    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: plain(item) for key, item in value.items()}
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return list(value) if isinstance(value, tuple) else value

    return plain({
        **asdict(profile),
        "clipped": profile.clipped,
        "reference": {
            "tone": REFERENCE_TONE,
            "ess_db": REFERENCE_ESS_DB,
            "spread_db": REFERENCE_SPREAD_DB,
        },
    })


def none_open(media: Path) -> None:
    """Raise ValueError, with what to do, when `media` has a session."""
    if (workspace(media) / SESSION).exists():
        raise ValueError(
            f"a session of {media.name} is open: go on with 'podio tune {media} "
            f"status', or end it with 'accept' or 'discard'"
        )


def started(begun: Begun, words: str | None, options: Options) -> dict[str, Any]:
    """Open the session of a take that was measured, with what is heard in
    it: words of levers.COMPLAINTS with commas between them, or none.

    A take that has no settings of its own yet starts from the chain the
    measures give it. One that has them starts from those: they may have
    been set by ear, and a measure does not know better than an ear. What
    no stage can mend is said of either.
    """
    media, take = begun.media, begun.take
    none_open(media)
    heard = tuple(word.strip() for word in (words or "").split(",") if word.strip())
    proposal = begun.proposal()
    chain, proposed = take.chain, []
    if not _own_settings(take, begun.of_rig):
        chain, proposed = proposal.chain, proposal.reasons
    about = {
        "take": take.name,
        "source": {"name": take.source.name, **_mark(take.source)},
        "config": _digest(media.parent / EPISODE_CONFIG),
        "rig": take.rig,
        "rig_chain": begun.of_rig,
        "audio_delay_frames": take.audio_delay_frames,
        "base": take.chain,
        "proposed": proposed,
        "warnings": proposal.warnings,
    }
    session = Session(
        begun.profile, chain, random.SystemRandom().getrandbits(32),
        (Heard(heard or (NOTHING,)),),
    )
    return _kept(media, session, about, options)


def _start(media: Path, options: Options, value: str | None) -> dict[str, Any]:
    # Looked at before the take is measured: that takes half a minute of a
    # take of an hour.
    none_open(media)
    return started(begin(media, options), value, options)


def _opened(media: Path, options: Options) -> tuple[Session, dict[str, Any]]:
    """The session of `media` and what is kept with it.

    Raises ValueError, with what to do, when there is none, or when the
    take, its audio.toml or its rig is not as it was when the session
    started: the chain so far was set for what they were.
    """
    path = workspace(media) / SESSION
    if not path.exists():
        raise ValueError(
            f"no session of {media.name} is open: start one with 'podio tune "
            f"{media} start WORDS'"
        )
    try:
        session, about = from_json(path.read_text())
    except ValueError as error:
        raise ValueError(f"{path}: {error}; remove it to start again") from None
    source = media.with_name(about["source"]["name"])
    changed = [
        str(what) for what, same in (
            (source, source.is_file()
             and {"name": source.name, **_mark(source)} == about["source"]),
            (media.parent / EPISODE_CONFIG,
             _digest(media.parent / EPISODE_CONFIG) == about["config"]),
        ) if not same
    ]
    if options.rig not in (None, about["rig"]):
        changed.append(f"the rig given (--rig {options.rig}, and it was {about['rig']})")
    elif rig_chain(options.rigs, about["rig"]) != about["rig_chain"]:
        changed.append(f"the rig {about['rig']}")
    if changed:
        raise ValueError(
            f"{' and '.join(changed)} changed since the session of {media.name} "
            f"started: end it with 'podio tune {media} discard', then start again"
        )
    return session, about


def _kept(
    media: Path, session: Session, about: dict[str, Any], options: Options
) -> dict[str, Any]:
    """Write the session back, once it is known to be a sound one, and say
    where it stands."""
    replay(session)
    directory = workspace(media)
    directory.mkdir(parents=True, exist_ok=True)
    with ffmpeg.whole(directory / SESSION) as written:
        written.write_text(to_json(session, about))
    return _shown(media, session, about, options)


def _shown(
    media: Path, session: Session, about: dict[str, Any], options: Options
) -> dict[str, Any]:
    """Where a session stands, as a report, with its pair rendered.

    The pair is rendered each time, not only when the session moved: what is
    on disk is then never the pair of another state.
    """
    position = replay(session)
    directory = workspace(media)
    state = position.state
    name, steps = STATES[type(state)]
    profile = session.profile
    measured = Measured(floor_db=profile.floor_db)
    with ffmpeg.whole(directory / CANDIDATE) as written:
        written.write_text(take_section(
            media.parent, about["take"], about["rig"], about["rig_chain"],
            position.chain,
        ) or f"# [takes.{about['take']}] has nothing to set: the chain is as "
             f"the rig {about['rig']} has it.\n")
    report: dict[str, Any] = {
        "version": VERSION,
        "file": str(media),
        "take": about["take"],
        "rig": about["rig"],
        "state": name,
        "heard": list(session.events[0].words),
        "notes": list(position.notes),
        "lever": None,
        "pair": None,
        "told": position.told and {
            **asdict(position.told), "unit": LEVERS[position.told.lever].unit,
        },
        "suggested": list(position.left),
        "answers": position.answers,
        "answers_left": max(0, MOST_ANSWERS - position.answers),
        "next": [
            step for step in steps if step != "undo" or len(session.events) > 1
        ],
        "measurements": measurements(profile),
        "proposed": about["proposed"],
        "warnings": about["warnings"],
        "changes": changes(about["base"], position.chain, measured),
        "candidate": str(directory / CANDIDATE),
    }
    if position.pair is None:
        for stale in (FIRST, SECOND):
            (directory / stale).unlink(missing_ok=True)
        return report
    lever = LEVERS[state.lever]
    excerpt = profile.excerpts[lever.excerpt]
    pair = render(
        media.with_name(about["source"]["name"]), position.pair, measured,
        options.rnnoise_models, excerpt, directory,
    )
    values = (
        (state.gentler, state.stronger) if isinstance(state, Comparing)
        else (state.before, state.after)
    )
    report["lever"] = {
        "name": lever.name,
        "purpose": lever.purpose,
        "harm": lever.harm,
        "unit": lever.unit,
        # In the order of their size: not the order they are heard in.
        "between": sorted(values),
    }
    report["pair"] = {
        "first": str(pair.first),
        "second": str(pair.second),
        "excerpt": {
            "purpose": lever.excerpt, "start": excerpt[0], "seconds": excerpt[1],
        },
        "loudness_difference_lu": round(pair.difference_lu, 2),
    }
    return report


def _status(media: Path, options: Options, value: None) -> dict[str, Any]:
    return _shown(media, *_opened(media, options), options)


def _play(media: Path, options: Options, value: None) -> dict[str, Any]:
    report = _status(media, options, None)
    if report["pair"] is None:
        raise ValueError("there is no pair to play: pick a lever first")
    if options.play:
        ffmpeg.play([Path(report["pair"]["first"]), Path(report["pair"]["second"])])
    return report


def _then(event: Callable[[str], Any]):
    """A step that adds one event to the session."""
    def step(media: Path, options: Options, value: str) -> dict[str, Any]:
        session, about = _opened(media, options)
        return _kept(media, session.then(event(value)), about, options)
    return step


def _undo(media: Path, options: Options, value: None) -> dict[str, Any]:
    session, about = _opened(media, options)
    return _kept(media, session.undone(), about, options)


def write(
    media: Path, take: str, rig: str, of_rig: list[Spec], chain: list[Spec],
    audio_delay_frames: int, options: Options,
) -> dict[str, str | None]:
    """Set the take to `chain` in the audio.toml beside it, and write the
    chain as a rig when that is asked for.

    Whatever would stop either is found before anything is written.
    """
    rig_file = None
    if options.save_rig is not None:
        assert options.rigs_directory is not None
        rig_file = rig_path(options.rigs_directory, options.save_rig, force=options.force)
    config = media.parent / EPISODE_CONFIG
    was_there = config.exists()
    written = write_take(media.parent, take, rig, of_rig, chain)
    if rig_file is not None:
        write_rig(rig_file, chain, audio_delay_frames, media.name)
    return {
        "wrote": written and str(written),
        "backup": str(config) + BACKUP_SUFFIX if written and was_there else None,
        "rig_written": rig_file and str(rig_file),
    }


def _ended(media: Path) -> None:
    """Remove the session of `media`, and each directory it leaves empty."""
    directory = workspace(media)
    for name in (SESSION, CANDIDATE, FIRST, SECOND):
        (directory / name).unlink(missing_ok=True)
    for emptied in (directory, directory.parent, directory.parent.parent):
        if emptied.is_dir() and not any(emptied.iterdir()):
            emptied.rmdir()


def _accept(media: Path, options: Options, value: None) -> dict[str, Any]:
    session, about = _opened(media, options)
    position = replay(session)
    done = write(
        media, about["take"], about["rig"], about["rig_chain"], position.chain,
        about["audio_delay_frames"], options,
    )
    _ended(media)
    return {
        "version": VERSION,
        "file": str(media),
        "take": about["take"],
        "rig": about["rig"],
        "state": "accepted",
        **done,
        "changes": changes(
            about["base"], position.chain, Measured(floor_db=session.profile.floor_db)
        ),
        "next": [],
    }


def _discard(media: Path, options: Options, value: None) -> dict[str, Any]:
    if not (workspace(media) / SESSION).exists():
        raise ValueError(f"no session of {media.name} is open: nothing to discard")
    _ended(media)
    return {
        "version": VERSION, "file": str(media), "take": media.stem,
        "state": "discarded", "next": [],
    }


def _pick(value: str) -> Answered:
    if value not in PICKS:
        raise ValueError(f"an answer is one of {', '.join(PICKS)}, not {value!r}")
    return Answered(value)


@dataclass(frozen=True)
class Step:
    """One step of a session: what runs it, and what it takes with it."""

    run: Callable[[Path, Options, Any], dict[str, Any]]
    #: What VALUE is for the step. Empty for a step that takes none.
    value: str = ""
    #: Whether the step can do without its value.
    optional: bool = False


#: Every step, by its name on the command line.
STEPS: dict[str, Step] = {
    "start": Step(
        _start, "what is heard, as words with commas between them", optional=True
    ),
    "status": Step(_status),
    "lever": Step(_then(Picked), "the name of a lever"),
    "play": Step(_play),
    "answer": Step(_then(_pick), f"one of {', '.join(PICKS)}"),
    "undo": Step(_undo),
    "accept": Step(_accept),
    "discard": Step(_discard),
}


def step(name: str, media: Path, options: Options, value: str | None = None) -> dict:
    """Run the step `name` on the session of `media`, and give its report.

    Raises ValueError, in one line, for a step that cannot be taken.
    """
    chosen = STEPS[name]
    if value is None and chosen.value and not chosen.optional:
        raise ValueError(f"'{name}' needs a value: {chosen.value}")
    if value is not None and not chosen.value:
        raise ValueError(f"'{name}' takes no value, and got {value!r}")
    return chosen.run(media, options, value)


def auto(media: Path, options: Options) -> tuple[list[str], list[str], dict]:
    """Set the take `media` from its measures alone, asking nothing.

    Gives the reason for each change, what no stage can mend, and what was
    written. Raises ValueError for a take that has settings of its own, which
    can be the work of a session, unless `options.force`.
    """
    take, of_rig = _read(media, options)
    if _own_settings(take, of_rig) and not options.force:
        raise ValueError(
            f"{media.name} has settings of its own in "
            f"{media.parent / EPISODE_CONFIG}: go on from them with 'podio tune "
            f"{media}', or measure it again and replace them with --force"
        )
    begun = Begun(media, take, of_rig, measure(take.source))
    proposal = begun.proposal(keep_set=not options.force)
    done = write(
        media, begun.take.name, begun.take.rig, begun.of_rig, proposal.chain,
        begun.take.audio_delay_frames, options,
    )
    return proposal.reasons, proposal.warnings, done


def guide() -> str:
    """The instructions for an agent, with every lever and every word for
    what is heard as the tables have them now."""
    levers = "\n".join(
        f"- `{lever.name}`: {lever.purpose}. From {lever.shown(lever.gentle)} to "
        f"{lever.shown(lever.strong)}"
        + ("" if lever.rest == lever.gentle else f", at rest at {lever.shown(lever.rest)}")
        + f". Too strong: {lever.harm}. Judged on the excerpt `{lever.excerpt}`."
        for lever in LEVERS.values()
    )
    words = "\n".join(
        f"- `{word}`: {complaint.heard}. "
        + (
            f"Levers: {', '.join(f'`{name}`' for name in complaint.levers)}."
            if complaint.levers else
            f"No lever: {complaint.instead}." if complaint.instead else
            "Levers: those whose measure is furthest off the reference voices."
        )
        for word, complaint in COMPLAINTS.items()
    )
    return GUIDE.read_text().replace("{{levers}}", levers).replace("{{words}}", words)
