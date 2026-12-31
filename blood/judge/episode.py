"""Byte-for-byte episode edits, refusal cases, backups and saved rigs."""

import json
import random
import tempfile
from pathlib import Path

from check import compare
from tuning import profiles

from podio import autotune, episode


def cases(root, rng):
    for i, (p, chain) in enumerate(profiles(rng, 240)):
        name = rng.choice(["guest", "me and you", "dot.name", "têst", 'a"b', "a-b_2"])
        key = rng.choice([json.dumps(name), f"'{name}'", json.dumps(name, ensure_ascii=False)])
        head = f"[ takes . {key} ] # mine\n"
        own = head + 'audio_delay_frames = 2\n' + f"[takes.{key}.censor]\nwordlist='local.toml'\n"
        other = "\n# another take\n[takes.other]\nrig = 'josh'\n"
        text = rng.choice([None, "", other, other + own, own + other, own + other + f"[takes.{key}.gate]\nenabled=false\n",
                          f"[takes]\n{key}={{ rig='josh' }}\n", f"takes.{key}.rig = 'josh'\n", own + "\n# keep this too\n"])
        if text and rng.randrange(3) == 0:
            text = text.replace("\n", "\r\n")
        directory = root / str(i)
        directory.mkdir()
        audio = directory / "audio.toml"
        if text is not None:
            audio.write_text(text)
        rig = rng.choice([name, "default"])
        changed = chain if rng.randrange(4) == 0 else autotune.propose(p, chain).chain
        frames = rng.randrange(-8, 8)
        take = name + ".wav"
        section = episode.take_section(directory, name, rig, chain, changed)
        rig_text = episode.rig_text("mine", changed, frames, take)
        try:
            new = episode.rewritten(text or "", name, episode.take_table(
                episode._read(directory, name)[2], name, rig, chain, changed), audio)
        except ValueError as exc:
            expected = [section, str(exc), text, None, rig_text]
        else:
            written = new != (text or "")
            expected = [section, str(audio) if written else None, new if written else text, text if written else None, rig_text]
        yield dict(directory=str(directory), name=name, rig=rig, original=chain, chain=changed, frames=frames), expected


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        compare("episode", cases(Path(tmp), random.Random(2900)))
