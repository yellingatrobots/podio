"""One class per stage.

Each stage declares its parameters in dB or plain units and emits the ffmpeg
filter fragment for them. ffmpeg's own units — agate's linear thresholds,
afftdn's clamped noise floor — are converted here so config never has to know
about them.
"""

from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from .levels import Measured, db_to_linear, resolve_db


def _readable_db(value: float | str) -> float | str:
    """Reject a dB value that could never resolve, whatever the take measures."""
    resolve_db(value, Measured(floor_db=0.0))
    return value


#: A level in dB, or an auto value such as "floor+12". Checked when the stage
#: is built, so a misspelled reference stops prep before any work, not after
#: the take has been measured.
DbParam = Annotated[float | str, AfterValidator(_readable_db)]

# The limits on the fields below are ffmpeg's own (`ffmpeg -h filter=NAME`).
# A value ffmpeg would refuse is refused here instead, before any work. One
# limit is tighter than ffmpeg's: it takes a frequency or a width of zero,
# which no filter here does anything useful with.
Hertz = Annotated[float, Field(gt=0, le=999_999)]
Milliseconds = Annotated[float, Field(ge=0.01, le=9000)]
Fraction = Annotated[float, Field(ge=0, le=1)]


def _n(value: float) -> str:
    """Format a plain number without trailing zeros."""
    return f"{value:g}"


def _linear(db: float) -> str:
    """Format a linear amplitude for filters that refuse dB."""
    return f"{db_to_linear(db):.5f}".rstrip("0").rstrip(".")


def _on_time(fragment: str, late_samples: int) -> str:
    """`fragment`, a filter that gives its audio out `late_samples` late,
    made to give it out at the sample it went in, and as long as it went in.

    The filter is fed that many samples of silence after the last, and the
    same number are cut from the start of what it gives. Left late, the voice
    is behind the picture and behind the other take of the episode.
    """
    return (
        f"apad=pad_len={late_samples},{fragment}"
        f",atrim=start_sample={late_samples},asetpts=PTS-STARTPTS"
    )


class Stage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    #: A value to show beside a setting whose default says little, e.g. [].
    examples: ClassVar[dict[str, Any]] = {}

    def filter(self, measured: Measured, models_dir: Path) -> str:
        raise NotImplementedError


class Highpass(Stage):
    name: Literal["highpass"] = "highpass"
    f: Hertz = 80.0

    def filter(self, measured: Measured, models_dir: Path) -> str:
        return f"highpass=f={_n(self.f)}"


class Afftdn(Stage):
    """Spectral subtraction. The right tool for a steady fan or HVAC."""

    name: Literal["afftdn"] = "afftdn"
    noise_floor_db: DbParam = "floor"
    reduction_db: float = Field(default=12.0, ge=0.01, le=97)
    track_noise: bool = True
    #: afftdn gives its audio out this many samples late at the working rate
    #: of 48 kHz (25 ms: half of its window), whatever its settings. Measured
    #: with ffmpeg 9.0.2, and held by a test against the ffmpeg at hand.
    LATE_SAMPLES: ClassVar[int] = 1200

    def filter(self, measured: Measured, models_dir: Path) -> str:
        floor = resolve_db(self.noise_floor_db, measured)
        clamped = min(-20.0, max(-80.0, floor))
        return _on_time(
            f"afftdn=nf={_n(clamped)}:nr={_n(self.reduction_db)}"
            f":tn={int(self.track_noise)}",
            self.LATE_SAMPLES,
        )


class RNNoise(Stage):
    """Neural denoiser. Judges voice vs not-voice, so it can chew laughter.

    The models are trained at 48 kHz and arnndn will not run at anything else,
    which is one of the reasons the chain is pinned to that rate.
    """

    name: Literal["rnnoise"] = "rnnoise"
    enabled: bool = False
    model: str = "lq"
    #: arnndn gives its audio out one of its frames late: 10 ms at 48 kHz.
    #: Measured and held as that of afftdn is.
    LATE_SAMPLES: ClassVar[int] = 480

    def filter(self, measured: Measured, models_dir: Path) -> str:
        model = models_dir / f"{self.model}.rnnn"
        if not model.is_file():
            raise ValueError(
                f"no RNNoise model at {model}; set $RNNOISE_MODELS to the "
                f"directory holding the .rnnn files, or pass --rnnoise-models"
            )
        return _on_time(f"arnndn=m={model}", self.LATE_SAMPLES)


class Gate(Stage):
    name: Literal["gate"] = "gate"
    threshold_db: DbParam = "floor+12"
    range_db: float = Field(default=-40.0, le=0)
    ratio: float = Field(default=6.0, ge=1, le=9000)
    attack_ms: Milliseconds = 5.0
    release_ms: Milliseconds = 250.0

    def filter(self, measured: Measured, models_dir: Path) -> str:
        threshold = resolve_db(self.threshold_db, measured)
        return (
            f"agate=threshold={_linear(threshold)}:range={_linear(self.range_db)}"
            f":ratio={_n(self.ratio)}:attack={_n(self.attack_ms)}"
            f":release={_n(self.release_ms)}"
        )


class Band(BaseModel):
    model_config = ConfigDict(extra="forbid")

    f: Hertz
    width: float = Field(default=1.0, gt=0, le=99_999)
    gain_db: float = Field(ge=-900, le=900)


class Eq(Stage):
    name: Literal["eq"] = "eq"
    enabled: bool = False
    bands: list[Band] = []
    examples: ClassVar[dict[str, Any]] = {"bands": [
        {"f": 250, "width": 1.2, "gain_db": -3},
        {"f": 3500, "width": 0.9, "gain_db": 2.5},
    ]}

    def filter(self, measured: Measured, models_dir: Path) -> str:
        return ",".join(
            f"equalizer=f={_n(b.f)}:t=q:w={_n(b.width)}:g={_n(b.gain_db)}"
            for b in self.bands
        )


class Compressor(Stage):
    name: Literal["compressor"] = "compressor"
    threshold_db: float = Field(default=-18.0, ge=-60, le=0)
    ratio: float = Field(default=3.0, ge=1, le=20)
    attack_ms: float = Field(default=5.0, ge=0.01, le=2000)
    release_ms: Milliseconds = 60.0

    def filter(self, measured: Measured, models_dir: Path) -> str:
        return (
            f"acompressor=threshold={_n(self.threshold_db)}dB:ratio={_n(self.ratio)}"
            f":attack={_n(self.attack_ms)}:release={_n(self.release_ms)}"
        )


class Deesser(Stage):
    name: Literal["deesser"] = "deesser"
    intensity: Fraction = 0.4
    frequency: Fraction = 0.5
    max_reduction: Fraction = 0.5

    def filter(self, measured: Measured, models_dir: Path) -> str:
        return (
            f"deesser=i={_n(self.intensity)}:f={_n(self.frequency)}"
            f":m={_n(self.max_reduction)}"
        )


#: A stage is keyed by the `name` it already declares — the one a config writes
#: and pydantic validates against. Nothing has to restate it.
REGISTRY: dict[str, type[Stage]] = {
    cls.model_fields["name"].default: cls
    for cls in (Highpass, Afftdn, RNNoise, Gate, Eq, Compressor, Deesser)
}


def build_stage(spec: dict[str, Any]) -> Stage:
    """The stage a table of a rig or an audio.toml describes.

    Raises ValueError, in one line a person can act on, for a stage podio
    does not have, a setting the stage does not have, or a value out of range.
    """
    spec = dict(spec)
    name = spec.get("name")
    if name not in REGISTRY:
        known = ", ".join(sorted(REGISTRY))
        raise ValueError(f"unknown stage {name!r}; available stages are: {known}")
    try:
        return REGISTRY[name](**spec)
    except ValidationError as error:
        problems = "; ".join(_problem(e) for e in error.errors())
        raise ValueError(f"stage {name}: {problems}") from None


def _problem(error: Any) -> str:
    """One pydantic error as `setting: what is wrong with it`."""
    setting = ".".join(str(part) for part in error["loc"])
    if error["type"] == "extra_forbidden":
        return f"unknown setting {setting}"
    return f"{setting}: {error['msg'].removeprefix('Value error, ')}"


def build_chain(
    specs: list[dict[str, Any]], measured: Measured, models_dir: Path
) -> str:
    """The enabled stages of a chain, in order, as one filter string.

    Nothing here knows about sample rates: `ffmpeg.render_command` pins the
    working rate ahead of this, so a stage only ever emits its own filter.
    """
    stages = [s for s in (build_stage(spec) for spec in specs) if s.enabled]
    return ",".join(f for f in (s.filter(measured, models_dir) for s in stages) if f)


def check_chain(specs: list[dict[str, Any]], models_dir: Path) -> None:
    """Raise ValueError now for whatever would stop this chain being built.

    Building it against a stand-in measurement finds what the stages' own
    fields cannot say: an RNNoise model that is not on disk. Nothing a stage
    emits can fail on the floor itself, so the stand-in's value is immaterial.
    """
    build_chain(specs, Measured(floor_db=-60.0), models_dir)
