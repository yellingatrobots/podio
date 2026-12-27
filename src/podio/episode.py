"""Writing what a take was set to: its tables in audio.toml, or a rig.

An audio.toml is written by hand. It has the comments of the person who
keeps it and the settings of the other takes, and none of that is podio's
to touch. So only the lines of the one take are replaced, the rest stays
byte for byte, and the new text is read back before it is written: it must
say what the old text said, with the tables of that take as they were
asked for. A file that podio cannot change that way is left as it is.
"""

import copy
import json
import re
import tomllib
from pathlib import Path

from . import ffmpeg
from .config import EPISODE_CONFIG, NON_STAGE_TABLES, TAKE_KEYS, Spec, toml_value
from .stages import build_stage

#: The old audio.toml is kept under this name, beside the new one.
BACKUP_SUFFIX = ".bak"
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_BASIC_KEY = re.compile(r'"(?:[^"\\]|\\.)*"')
_LITERAL_KEY = re.compile(r"'[^']*'")


def take_table(
    old: Spec, name: str, rig: str, rig_chain: list[Spec], chain: list[Spec]
) -> Spec:
    """The [takes.NAME] table that gives `chain` to a take on the rig `rig`.

    `old` is the table the take has now. What it says of the audio delay and
    of the censor is kept. The rig is named when it is not the one named
    after the take, or when it was named already. Of each stage, only the
    settings that are not as the rig has them are there.
    """
    table: Spec = {}
    if rig != name or "rig" in old:
        table["rig"] = rig
    for key in sorted(TAKE_KEYS - {"rig"}) + sorted(NON_STAGE_TABLES):
        if key in old:
            table[key] = old[key]
    for of_rig, spec in zip(rig_chain, chain, strict=True):
        assert of_rig["name"] == spec["name"]
        was, now = build_stage(of_rig).model_dump(), build_stage(spec).model_dump()
        own = {setting: value for setting, value in now.items() if was[setting] != value}
        if own:
            table[spec["name"]] = own
    return table


def _key(name: str) -> str:
    """A name as a key of a TOML table: bare where it can be."""
    return name if _BARE_KEY.fullmatch(name) else toml_value(name)


def _lines(header: str, settings: Spec) -> str:
    return "\n".join([
        f"[{header}]", *(f"{key} = {toml_value(value)}" for key, value in settings.items())
    ])


def section(name: str, table: Spec) -> str:
    """The lines of a take in audio.toml: its table, then one for each of
    its tables. Nothing for a take with nothing to say, and no header with
    nothing under it: a person would not write one."""
    if not table:
        return ""
    header = f"takes.{_key(name)}"
    own = {key: value for key, value in table.items() if not isinstance(value, dict)}
    tables = [
        _lines(f"{header}.{_key(key)}", value)
        for key, value in table.items() if isinstance(value, dict)
    ]
    return "\n\n".join([*([_lines(header, own)] if own else []), *tables]) + "\n"


#: The three ways to write a key in the header of a table, and how each is
#: read.
_KEYS = (
    (_BASIC_KEY, json.loads),
    (_LITERAL_KEY, lambda key: key[1:-1]),
    (_BARE_KEY, str),
)


def _header(line: str) -> tuple[str, ...] | None:
    """The table a line is the header of, as the keys of its path. () for
    the header of a table in an array. None for a line that is no header."""
    text = line.strip()
    if text.startswith("[["):
        return () if re.fullmatch(r"\[\[.*\]\]\s*(#.*)?", text) else None
    if not text.startswith("["):
        return None
    path: list[str] = []
    rest = text[1:]
    while True:
        rest = rest.lstrip()
        key = next(
            ((found, read) for pattern, read in _KEYS if (found := pattern.match(rest))),
            None,
        )
        if key is None:
            return None
        found, read = key
        try:
            path.append(read(found.group(0)))
        except json.JSONDecodeError:
            return None
        rest = rest[found.end():].lstrip()
        if rest.startswith("."):
            rest = rest[1:]
            continue
        after = rest[1:].strip()
        if rest.startswith("]") and (not after or after.startswith("#")):
            return tuple(path)
        return None


def _aside(line: str) -> bool:
    """Whether a line is blank or a comment."""
    return not line.strip() or line.lstrip().startswith("#")


def _own_lines(lines: list[str], name: str) -> list[bool]:
    """For each line, whether it is of a table of the take `name`.

    A table goes from its header to the next header. The blank lines and
    the comments at the end of the take's tables are not of them: they are
    what a person wrote above the table that comes next.
    """
    own = [False] * len(lines)
    inside = False
    for index, line in enumerate(lines):
        path = _header(line)
        if path is not None:
            inside = path[:2] == ("takes", name)
        own[index] = inside
    # From the end: a line is given back when the one after it is not the
    # take's, which then holds for the line before it too.
    for index in range(len(lines) - 1, -1, -1):
        after = index + 1 < len(lines) and own[index + 1]
        if own[index] and not after and _aside(lines[index]):
            own[index] = False
    return own


def rewritten(text: str, name: str, table: Spec, where: Path) -> str:
    """`text` of an audio.toml with the tables of the take `name` replaced by
    `table`, and every other line as it was.

    The new tables are where the first of the old ones was, or at the end.

    Raises ValueError, with nothing changed, when the take is not written as
    tables of its own: `where` is the file to name.
    """
    lines = text.splitlines(keepends=True)
    own = _own_lines(lines, name)
    new = section(name, table)
    if any(own):
        at = own.index(True)
        kept = [line for line, mine in zip(lines, own, strict=True) if not mine]
        before = sum(1 for mine in own[:at] if not mine)
        changed = "".join(kept[:before]) + new + "".join(kept[before:])
    else:
        gap = "" if not text or text.endswith("\n\n") else "\n" * (
            1 if text.endswith("\n") else 2
        )
        changed = text + (gap + new if new else "")
    wanted = copy.deepcopy(tomllib.loads(text))
    wanted.setdefault("takes", {})[name] = table
    refusal = ValueError(
        f"{where}: [takes.{name}] is not written as tables of its own (an "
        f"inline table, dotted keys, or a form podio does not know), so "
        f"podio cannot replace it and has written nothing; write it as "
        f"[takes.{name}] and [takes.{name}.STAGE] tables"
    )
    try:
        got = tomllib.loads(changed)
    except tomllib.TOMLDecodeError:
        raise refusal from None
    if _said(got) != _said(wanted):
        raise refusal
    return changed


def _said(episode: Spec) -> Spec:
    """What an audio.toml says, a take with nothing to say left out."""
    takes = {name: table for name, table in episode.get("takes", {}).items() if table}
    rest = {key: value for key, value in episode.items() if key != "takes"}
    return {**rest, "takes": takes} if takes else rest


def _read(directory: Path, name: str) -> tuple[bytes | None, str, Spec]:
    """The audio.toml in `directory`: its bytes, or None when there is none,
    its text, and the table it has for the take `name`."""
    path = directory / EPISODE_CONFIG
    old = path.read_bytes() if path.exists() else None
    text = "" if old is None else old.decode()
    return old, text, tomllib.loads(text).get("takes", {}).get(name, {})


def take_section(
    directory: Path, name: str, rig: str, rig_chain: list[Spec], chain: list[Spec]
) -> str:
    """The lines the take `name` gets in the audio.toml in `directory` when
    it is set to `chain`: what `write_take` would put there."""
    _, _, now = _read(directory, name)
    return section(name, take_table(now, name, rig, rig_chain, chain))


def write_take(
    directory: Path, name: str, rig: str, rig_chain: list[Spec], chain: list[Spec]
) -> Path | None:
    """Set the take `name` to `chain` in the audio.toml in `directory`.

    The file as it was is kept beside it as audio.toml.bak. Gives the file
    written, or None when it says what is asked already and is left alone.

    Raises ValueError, with nothing written, when podio cannot change the
    file and keep the rest of it.
    """
    path = directory / EPISODE_CONFIG
    old, text, now = _read(directory, name)
    changed = rewritten(text, name, take_table(now, name, rig, rig_chain, chain), path)
    if changed == text:
        return None
    if old is not None:
        with ffmpeg.whole(path.with_name(path.name + BACKUP_SUFFIX)) as written:
            written.write_bytes(old)
    with ffmpeg.whole(path) as written:
        written.write_bytes(changed.encode())
    return path


def rig_text(name: str, chain: list[Spec], audio_delay_frames: int, take: str) -> str:
    """A rig file for `chain`: every stage in order, every setting of it."""
    lines = [
        f"# {name}: a rig that podio tune wrote, from the take {take}.",
        "#",
        "# The full chain in order, each setting as that take was set. Levels are",
        '# dB throughout; "floor" means the measured noise floor of a take.',
    ]
    if audio_delay_frames:
        lines += ["", f"audio_delay_frames = {audio_delay_frames}"]
    for spec in chain:
        settings = build_stage(spec).model_dump()
        lines += ["", "[[stage]]", *(
            f"{key} = {toml_value(settings[key])}"
            for key in ("name", *(key for key in settings if key != "name"))
        )]
    return "\n".join(lines) + "\n"


def rig_path(directory: Path, name: str, *, force: bool) -> Path:
    """Where the rig `name` is written in `directory`.

    Raises ValueError for a name that is not a plain one, and for a rig that
    is there already unless `force`.
    """
    if not _BARE_KEY.fullmatch(name):
        raise ValueError(
            f"a rig is named with letters, digits, - and _, not {name!r}: its "
            f"name is the name of its file"
        )
    path = directory / f"{name}.toml"
    if path.exists() and not force:
        raise ValueError(f"the rig {name} is already at {path}; --force writes over it")
    return path


def write_rig(path: Path, chain: list[Spec], audio_delay_frames: int, take: str) -> Path:
    """Write `chain` as the rig file `path`, in a directory made if need be."""
    text = rig_text(path.stem, chain, audio_delay_frames, take)
    read_back = tomllib.loads(text)
    assert [build_stage(spec) for spec in read_back["stage"]] == [
        build_stage(spec) for spec in chain
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with ffmpeg.whole(path) as written:
        written.write_text(text)
    return path
