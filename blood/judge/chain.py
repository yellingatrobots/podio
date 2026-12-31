"""Exercise the config/stage boundary on disk and with random partial chains."""

import random
import tempfile
import tomllib
from pathlib import Path

from check import compare

from podio import config, stages
from podio.levels import Measured
from podio.rigs import Rigs

SHIPPED = Path("data/rigs")


def takes(tmp, rng):
    errors = ["bad=1", "takes=3", "censor=3", "[censor]\nwordlist=3", "[takes.ian]\nrig=3",
              "[takes.ian]\nrig='jsoh'", "[takes.ian", "[takes.ian]\naudio_delay_frames=true",
              "[takes.ian]\naudio_delay_frames=4.5", "[takes.ian]\nlimiter=true", "[takes.ian.foo]\nf=1",
              "[takes.ian.gate]\nplayer=true", "[takes.ian.afftdn]\nnoise_floor_db='flor'",
              "[takes.ian.gate]\nratio=0", "[takes.ian.censor]\nenabled=false", "[takes]\nian=3"]
    bad_rigs = ["[[stages]]\nname='highpass'", "stage='highpass'", "[[stage]]\nf=80",
                "[[stage]]\nname='compressor'\nratio=0.5", "audio_delay_frame=4", "audio_delay_frames=true"]
    for i in range(200):
        root = tmp / f"ep{i}"
        root.mkdir()
        rig, unnamed, name = None, None, "ian"
        if i < len(errors):
            (root / "audio.toml").write_text(errors[i])
            (root / "ian.toml").write_text((SHIPPED / "default.toml").read_text())
        elif i < len(errors) + len(bad_rigs):
            (root / "ian.toml").write_text(bad_rigs[i - len(errors)])
        else:
            name = rng.choice(["ian", "foz", "josh", "foz_dji", "josh_dji", "default"])
            if rng.randrange(3):
                lines = ["[censor]", "wordlist='episode.toml'", f"[takes.{name}]"]
                if rng.randrange(2):
                    lines += [f"rig='{rng.choice(['josh', 'foz', 'missing'])}'"]
                if rng.randrange(2):
                    lines += [f"audio_delay_frames={rng.randint(-8, 8)}"]
                if rng.randrange(2):
                    lines += [f"[takes.{name}.censor]", "wordlist='own.toml'"]
                lines += [f"[takes.{name}.highpass]", f"f={rng.randrange(40, 100)}"]
                (root / "audio.toml").write_text("\n".join(lines))
            if rng.randrange(2):
                (root / f"{name}.wav").touch()
            rig = rng.choice([None, None, "foz", "notthere"])
            unnamed = rng.choice([None, "default"])
        media = root / f"{name}.mp4"
        directories = [root, SHIPPED]
        case = dict(media=str(media), dirs=list(map(str, directories)), rig=rig, unnamed=unnamed)
        try:
            t = config.load_take(media, Rigs(tuple(directories)), rig, unnamed=unnamed)
            result = dict(name=t.name, source=str(t.source), rig=t.rig, delay=t.audio_delay_frames,
                          chain=config.toml_value(t.chain), wordlist=str(t.censor.wordlist) if t.censor.wordlist else None)
        except ValueError as exc:
            result = str(exc)
        yield case, result


def templates(rng):
    for _ in range(40):
        media = rng.sample(["josh.wav", "foz.wav", "default.wav", "foz_dji.mp4", "josh_dji.mp4", "new.mp4"], rng.randrange(7))
        yield dict(media=media, dirs=[str(SHIPPED)]), config.episode_template(list(map(Path, media)), Rigs((SHIPPED,)))


def chains(tmp, rng):
    (tmp / "lq.rnnn").touch()
    bad = [{}, dict(name="bad"), dict(name="gate", ratio=0, thresold_db=-9), dict(name="eq", bands="x"),
           dict(name="eq", bands=[dict(z=12), False, dict(f=-1, gain_db=1000, width=0)]),
           dict(name="highpass", f=1e6), dict(name="highpass", enabled="abc", f=[]), dict(name="rnnoise", model=3),
           dict(name="afftdn", track_noise=2, reduction_db="x", noise_floor_db=[]),
           dict(name="rnnoise", enabled=True, model="gone"), dict(name="gate", threshold_db="flor+12")]
    for i in range(700):
        specs = []
        if i < len(bad):
            specs.append(bad[i])
        else:
            for name in rng.sample(list(stages.REGISTRY), rng.randrange(8)):
                spec = {"name": name}
                for key in stages.REGISTRY[name].model_fields:
                    if key == "name" or rng.randrange(3) == 0:
                        continue
                    if key == "bands":
                        spec[key] = [dict(f=rng.randrange(1, 15000), gain_db=rng.uniform(-10, 10)) for _ in range(rng.randrange(5))]
                    elif key in ["enabled", "track_noise"]:
                        spec[key] = rng.choice([True, False, 0, "on"])
                    elif key == "model":
                        spec[key] = "lq"
                    elif key == "threshold_db" and name == "gate" or key == "noise_floor_db":
                        spec[key] = rng.choice(["floor+13.5", "floor", -60.4])
                    elif key in ["threshold_db", "range_db"]:
                        spec[key] = rng.uniform(-60, 2)
                    elif name == "deesser":
                        spec[key] = rng.uniform(-0.02, 1.02)
                    else:
                        spec[key] = rng.uniform(0, 100 if key != "ratio" else 24)
                specs.append(spec)
        source = "stage=" + config.toml_value(specs)
        specs = tomllib.loads(source)["stage"]
        floor = rng.uniform(-99, -10)
        try:
            result = dict(built=config.toml_value([stages.build_stage(s).model_dump() for s in specs]),
                          filters=stages.build_chain(specs, Measured(floor), tmp))
        except ValueError as exc:
            result = str(exc)
        yield dict(source=source, floor=floor, models=str(tmp)), result


if __name__ == "__main__":
    rng = random.Random(211)
    with tempfile.TemporaryDirectory(dir="out") as d:
        tmp = Path(d)
        compare("takes", takes(tmp, rng))
        compare("templates", templates(rng))
        compare("stages", chains(tmp, rng))
