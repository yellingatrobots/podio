"""Command-line entry point — the only place arguments are parsed, and where
the real WhisperX transcriber is constructed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import textwrap
from pathlib import Path

from . import __version__, capture, censor, ffmpeg, master, prep, speech, tune
from .adjust import INSET_SECONDS
from .bleep import TONE_HZ, render_file
from .clean import measure_chain, process, report
from .config import (
    EPISODE_CONFIG,
    USER_CONFIG,
    episode_template,
    find_rigs,
    find_takes,
    load_take,
    rigs_to_write,
    user_config_dir,
)
from .deliver import unsettled
from .detect import MIN_CONFIDENCE, Detection, transcribe_and_detect
from .interact import interact
from .levels import TARGET_LUFS, TRUE_PEAK_LIMIT_DB, meets_delivery
from .levers import COMPLAINTS, LEVERS
from .rigs import Rigs
from .stages import check_chain
from .transcribe import ASR_DEVICE, LANGUAGE, MODEL, WhisperXTranscriber
from .wordlist import WordList

#: Defaults shipped with the tool, used unless an episode names its own.
#: Package data, not repo paths: podio is run from the episode directory, and
#: once installed there is no checkout above it.
DATA = Path(__file__).resolve().parent / "data"
WORDLIST = DATA / "wordlist.toml"
RIGS = DATA / "rigs"


def _rigs(args) -> Rigs:
    """Where this command looks for rigs: --rigs alone, when it is given.

    Read when a command needs a rig and not before, so that a config.toml
    with a fault in it stops only the commands that read it.
    """
    return find_rigs(args.rigs, RIGS, user_config_dir())


def _cmd_prep(args) -> int:
    """Prep every file given: validated together, then run independently."""
    jobs = prep.plan(
        args.files,
        rigs=_rigs(args),
        rig=args.rig,
        bleep=not args.no_bleep,
        wordlist=args.wordlist,
        default_wordlist=WORDLIST,
        detection=Detection(
            model=args.model, asr_device=args.asr_device, language=args.language,
            inset=args.inset, min_confidence=args.min_confidence,
        ),
        rnnoise_models=args.models,
        keep_temp=args.keep_temp,
    )
    failed = prep.run(jobs, args.jobs or len(jobs))
    if failed:
        report(f"error: {failed} of {len(jobs)} file(s) failed")
        return 1
    return 0


def _cmd_master(args) -> int:
    """Bring the NLE's export to delivery loudness and encode it to publish."""
    source = args.file
    out = args.out or master.output_path(source)
    if not source.is_file():
        report(f"error: no file at {source}")
        return 1
    if out.resolve() == source.resolve():
        report(f"error: {out} is the file to master; name another with --out")
        return 1
    result = master.master(source, out, compress=not args.no_compress)

    rendered, delivered = result.leveled.rendered, result.delivered
    report(
        f"master export I {result.source.integrated_lufs:6.1f} LUFS"
        f"  TP {result.source.true_peak_db:5.1f} dB"
        f"  ->  I {rendered.integrated_lufs:6.1f} LUFS"
        f"  TP {rendered.true_peak_db:5.1f} dB"
        f"  ->  encoded I {delivered.integrated_lufs:6.1f} LUFS"
        f"  TP {delivered.true_peak_db:5.1f} dB"
    )
    if not result.leveled.settled:
        report(f"master WARN  {unsettled(result.leveled)}")
    if not meets_delivery(delivered.integrated_lufs, delivered.true_peak_db):
        report(
            f"master WARN  {out.name} is I {delivered.integrated_lufs:.1f} LUFS"
            f"  TP {delivered.true_peak_db:.1f} dB, outside "
            f"{TARGET_LUFS:g} LUFS / {TRUE_PEAK_LIMIT_DB:g} dBTP"
        )
    print(f"wrote {out}")
    return 0


def _cmd_censor(args) -> int:
    """Bleep one file as it is: no chain, no leveling, the picture copied."""
    source = args.file
    if not source.is_file():
        report(f"error: no file at {source}")
        return 1
    out = args.out or censor.output_path(
        source, has_picture=ffmpeg.has_picture(source)
    )
    if out.resolve() == source.resolve():
        report(f"error: {out} is the file to censor; name another with --out")
        return 1
    # Read before the model loads: a bad wordlist costs a second, not minutes.
    wordlist = WordList.from_file(args.wordlist)
    transcriber = WhisperXTranscriber(
        model_size=args.model, device=args.asr_device, language=args.language
    )
    with tempfile.TemporaryDirectory(prefix="podio_") as tmp:
        manifest, spans = censor.detect_into(
            source, Path(tmp), source.stem, wordlist, transcriber,
            inset=args.inset, min_confidence=args.min_confidence,
        )
        for span in json.loads(manifest.read_text())["spans"]:
            report(f"  {span['start']:9.2f} – {span['end']:9.2f}  {span['term']}"
                   f"  (heard {span['source_text']!r})")
        with ffmpeg.whole(out) as written:
            render_file(source, manifest, written, freq=args.freq)
    print(f"wrote {out} ({spans} span(s) bleeped)")
    return 0


def _cmd_init(args) -> int:
    """Write an audio.toml beside the takes, every setting at its default."""
    files = [Path(f) for f in args.files] or find_takes(Path.cwd())
    if not files:
        report(f"error: no takes in {Path.cwd()}; name the files to configure")
        return 1
    directories = {f.parent.resolve() for f in files}
    if len(directories) > 1:
        report("error: an audio.toml configures one directory; the files are in "
               + ", ".join(str(d) for d in sorted(directories)))
        return 1
    config = files[0].parent / EPISODE_CONFIG
    if config.exists() and not args.force:
        report(f"error: {config} exists; --force writes over it")
        return 1
    config.write_text(episode_template(files, _rigs(args)))
    print(f"wrote {config} ({', '.join(f.stem for f in files)})")
    return 0


def _cmd_devices(args) -> int:
    """List what this machine can record a bumper from.

    The numbers are podio's own, not the backend's, so that the same number
    means the same thing here as it does to `podio bumper --device`.
    """
    backend, devices = capture.discover()

    report(f"capture devices ({backend.format}):")
    for device in devices:
        print(f"{'*' if device.is_default else ' '} {device.index:>2}  {device.name}")
    # The devices go to stdout so the list can be piped, the commentary to
    # stderr so it is not. Two streams only stay in order if this one is pushed
    # out before the next thing is said on the other.
    sys.stdout.flush()
    report("\npodio bumper records from the system's own microphone unless "
           "--device names one of these")
    return 0


def _cmd_bumper(args) -> int:
    """Record a bumper straight to a file, at the rate prep writes.

    The overwrite check is the one podio does nowhere else: every other output
    can be rendered again from its inputs, and a recording cannot.
    """
    out = Path(args.out)
    if out.exists() and not args.force:
        report(f"error: {out} is already here; pass --force to record over it")
        return 1

    backend, devices = capture.discover()
    device = capture.resolve_device(args.device, devices, backend)

    known = next(
        (d.name for d in devices if d.spec == device),
        device or "the system's own microphone",
    )
    report(f"recording {out} from {known} — press q to stop")
    command = capture.record_command(backend, device, out, overwrite=args.force)
    try:
        status = ffmpeg.attach(command)
    except KeyboardInterrupt:
        # ffmpeg took the same interrupt and closed the file on its way out.
        status = 0

    if status != 0:
        # With --force a file was here before, so the file alone proves nothing.
        report(f"error: ffmpeg stopped with an error (exit {status}); "
               f"{out} is not a finished recording")
        return 1
    if not out.exists():
        report("error: nothing was recorded")
        return 1
    print(f"wrote {out}")
    return 0


def _cmd_speech(args) -> int:
    """Print where the speech of one file starts and ends, as JSON.

    Finding none is an answer, not an error: it is `"speech": null`.
    """
    source = args.file
    if not source.is_file():
        report(f"error: no file at {source}")
        return 1
    bounds = speech.find(source)
    found = None if bounds is None else {"start": bounds[0], "end": bounds[1]}
    print(json.dumps({"version": 1, "file": str(source), "speech": found}, indent=2))
    return 0


def _cmd_tune(args) -> int:
    """Set the chain of one take: by its measures, at the keys, or one step
    at a time for an agent."""
    if args.guide:
        print(tune.guide(), end="")
        return 0
    if args.file is None:
        report("error: name the take to tune: podio tune FILE")
        return 1
    if args.auto and args.step:
        report(f"error: --auto asks nothing and takes no step, and got {args.step!r}")
        return 1
    if args.save_rig and args.step not in (None, "accept"):
        report(f"error: --save-rig goes with accept or --auto: the step "
               f"{args.step!r} writes no rig")
        return 1
    options = tune.Options(
        rigs=_rigs(args), rig=args.rig, rnnoise_models=args.models,
        play=not args.no_play, save_rig=args.save_rig,
        rigs_directory=rigs_to_write(args.rigs, user_config_dir()),
        force=args.force,
    )
    # Whole, so that the paths a report gives are good from any directory.
    media = args.file.absolute()
    if args.step:
        print(json.dumps(tune.step(args.step, media, options, args.value), indent=2))
        return 0
    if not args.auto:
        return interact(media, options, input, print)
    reasons, warnings, done = tune.auto(media, options)
    name = media.stem
    for reason in reasons or ["the chain is kept as it is: no measure asks for a change"]:
        report(f"{name:6} {reason}")
    for warning in warnings:
        report(f"{name:6} WARN  {warning}")
    if done["backup"]:
        report(f"{name:6} the file as it was: {done['backup']}")
    if done["rig_written"]:
        print(f"wrote {done['rig_written']}")
    if done["wrote"]:
        print(f"wrote {done['wrote']} ([takes.{name}])")
    else:
        print(f"{media.parent / EPISODE_CONFIG} says this already, and is as it was")
    return 0


def _cmd_clean(args) -> int:
    """Clean and level each file on its own, with no detection or bleep."""
    rigs = _rigs(args)
    takes = [load_take(Path(f), rigs, args.rig) for f in args.files]
    for take in takes:
        check_chain(take.chain, args.models)
    for take in takes:
        if args.dry_run:
            _, chain = measure_chain(take, args.models)
            report(f"{take.name:6} chain {chain}")
            continue
        out = Path(take.source).with_name(f"{take.name}_cleaned.wav")
        with tempfile.TemporaryDirectory(prefix="podio_") as tmp, \
                ffmpeg.whole(out) as written:
            process(take, args.models, Path(tmp), written)
        print(f"wrote {out}")
    return 0


def _cmd_detect(args) -> int:
    wordlist = WordList.from_file(args.wordlist)
    transcriber = WhisperXTranscriber(
        model_size=args.model, device=args.asr_device, language=args.language
    )

    # Straight at the file: WhisperX decodes what its model needs, so converting
    # here first only did the same work twice. See censor.detect_into.
    transcript, manifest = transcribe_and_detect(
        args.audio, transcriber, wordlist,
        inset=args.inset, min_confidence=args.min_confidence,
    )

    manifest_path = Path(args.out)
    take_name = manifest_path.stem.removesuffix("_manifest")
    transcript_path = manifest_path.with_name(f"{take_name}_transcript.json")
    # Both are made before either is written: the two files or neither.
    manifest_json, transcript_json = manifest.to_json(), transcript.to_json()
    with ffmpeg.whole(manifest_path) as manifest_written, \
            ffmpeg.whole(transcript_path) as transcript_written:
        manifest_written.write_text(manifest_json)
        transcript_written.write_text(transcript_json)

    print(
        f"wrote {manifest_path} ({len(manifest.spans)} span(s) to bleep) "
        f"and {transcript_path} ({len(transcript.words)} words)"
    )
    return 0


def _cmd_bleep(args) -> int:
    with ffmpeg.whole(Path(args.out)) as written:
        render_file(args.audio, args.manifest, written, freq=args.freq)
    print(f"wrote {args.out}")
    return 0


def _cmd_mux(args) -> int:
    """Put a finished audio track over a source video: the last step of prep.

    The default is a QuickTime file whatever the source was, because that is
    the container the audio stays PCM in — see ffmpeg.PCM_CONTAINERS.
    """
    video = Path(args.video)
    out = Path(args.out) if args.out else video.with_name(f"{video.stem}_muxed.mov")
    frames = args.audio_delay_frames
    delay = frames / ffmpeg.frame_rate(video) if frames else 0.0
    if frames:
        report(f"audio delayed {frames} frame(s), {delay * 1000:+.1f} ms")
    with ffmpeg.whole(out) as written:
        ffmpeg.encode_video(video, args.audio, written, audio_delay_s=delay)
    print(f"wrote {out}")
    return 0


def _cmd_normalize(args) -> int:
    with ffmpeg.whole(Path(args.out)) as written:
        ffmpeg.normalize(args.audio, written)
    print(f"wrote {args.out}")
    return 0


#: The top-level help, written out because argparse lists subcommands flat.
OVERVIEW = """\
Make podcast recordings ready for production, and master the edit.

  podio prep FILE...   NAME.mp4 or NAME.wav ──▶ clean ──▶ -16 LUFS ──▶ bleep
                       ──▶ NAME_prepped.mov or NAME_prepped.wav
  podio master FILE    the NLE's export ──▶ compress ──▶ -16 LUFS
                       ──▶ FILE_mastered.mp4
  podio censor FILE    bleep one file as it is: no clean, no leveling
                       ──▶ FILE_censored.wav, or FILE_censored.mov for a video
  podio init [FILE...] write audio.toml: every setting, at its default
  podio tune FILE      set the chain of one take: by its measures, by ear
                       with pairs to compare, or through an agent
                       ──▶ [takes.NAME] in the audio.toml beside FILE
  podio devices        list the microphones a bumper can be recorded from
  podio bumper [OUT]   record an intro or outro straight to a 48 kHz wav
  podio speech FILE    print where the speech of FILE starts and ends

  podio debug STEP     run one step of prep on its own:
    podio debug clean      the chain and -16 LUFS, no bleep
    podio debug detect     transcribe and match ──▶ a manifest to edit
    podio debug bleep      the tone over each span of a manifest
    podio debug mux        audio over a video's picture
    podio debug normalize  16 kHz mono, as WhisperX hears it

'podio COMMAND --help' shows a command's steps and options.
"""

DEBUG_OVERVIEW = """\
debug: run one step of prep on its own, to find what went wrong.

  podio debug clean FILE...       the chain and -16 LUFS ──▶ NAME_cleaned.wav
                                  (--dry-run: print the noise floor and the
                                  resolved chain, write nothing)
  podio debug detect AUDIO        transcribe, match the wordlist
                                  ──▶ manifest.json + NAME_transcript.json
  podio debug bleep AUDIO MANIFEST  tone over each span ──▶ censored.wav
  podio debug mux VIDEO AUDIO     audio over the picture ──▶ VIDEO_muxed.mov
  podio debug normalize AUDIO     16 kHz mono, as WhisperX hears it
"""


def _positive(text: str) -> int:
    """A whole number of one or more, for argparse."""
    try:
        number = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"{number} is not one or more")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="podio",
        # Spelled out because the command list is suppressed, and with it
        # argparse's own mention of COMMAND.
        usage="podio [-h] [--version] COMMAND ...",
        description=OVERVIEW,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"podio {__version__}"
    )
    sub = parser.add_subparsers(
        dest="command", required=True, metavar="COMMAND", help=argparse.SUPPRESS,
        prog="podio",
    )

    def command(name: str, description: str):
        """Add a subcommand. Its description opens with its one-line summary."""
        # Blank lines go, indentation stays: a block that opens with its
        # diagram is indented, and that indent is part of the diagram.
        body = textwrap.dedent(description).strip("\n")
        return sub.add_parser(
            name,
            description=body,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    def listed(what: str, names) -> str:
        """A list of names for a description, in lines as wide as the rest
        and indented as the block they are put in."""
        text = textwrap.fill(f"{what}: {', '.join(names)}.", width=68)
        return text.replace("\n", "\n" + " " * 8)

    def add_rigs_argument(p):
        # No default here: one given by hand is read alone, and that has to
        # be told apart from none given.
        p.add_argument("--rigs", type=Path, default=None, metavar="DIR",
                       help=f"the one directory to read rig files from "
                            f"(default: the directory {USER_CONFIG} names, "
                            f"then the rigs podio ships)")

    def add_take_arguments(p):
        add_rigs_argument(p)
        p.add_argument("--rig", default=None, metavar="NAME",
                       help="the rig for every FILE, over audio.toml's and the "
                            "one named after the file")
        p.add_argument("--rnnoise-models", dest="models", type=Path,
                       default=Path(os.environ.get("RNNOISE_MODELS", "")),
                       help="directory of .rnnn files for rnnoise "
                            "(default: $RNNOISE_MODELS)")

    def add_detect_arguments(group, *, wordlist_default, wordlist_help):
        group.add_argument("--wordlist", type=Path, default=wordlist_default,
                           help=wordlist_help)
        group.add_argument(
            "--model", default=MODEL,
            help=f"WhisperX model (default {MODEL}; large-v3 for higher accuracy)",
        )
        group.add_argument(
            "--asr-device", default=ASR_DEVICE,
            help=f"where WhisperX runs: cpu or cuda (default {ASR_DEVICE})",
        )
        group.add_argument(
            "--language", default=LANGUAGE,
            help=f"the language spoken (default {LANGUAGE})",
        )
        group.add_argument(
            "--min-confidence", type=float, default=MIN_CONFIDENCE,
            help=f"drop words heard below this ASR confidence "
                 f"(default {MIN_CONFIDENCE:g}: keep all)",
        )
        group.add_argument(
            "--inset", type=float, default=INSET_SECONDS,
            help=f"seconds to shrink each span edge inward "
                 f"(default {INSET_SECONDS:g})",
        )

    p_prep = command(
        "prep",
        f"""
        make each FILE ready for the NLE.

          NAME.mp4 or NAME.wav
            1  clean   the rig's chain, at 48 kHz
            2  level   -16 LUFS integrated, under -1 dBTP
            3  detect  transcribe (WhisperX), match the wordlist
            4  bleep   a tone over each word found, or over the stem in it
          ──▶ NAME_prepped.mov (picture copied, 24-bit PCM)
              or NAME_prepped.wav (24-bit, 48 kHz)

        A NAME.wav beside NAME.mp4 is the audio; the mp4 then only gives the
        picture. The rig is --rig if given, else the one an audio.toml beside
        the file names in [takes.NAME] rig = "...", else the one named NAME.
        A rig is looked for in the directory that rigs = "DIR" names in
        {USER_CONFIG} in $XDG_CONFIG_HOME/podio (~/.config/podio), or in
        rigs/ there when it names none, then among the rigs podio ships.
        --rigs DIR is read alone.
        Every file is checked before any work starts; then they run in
        parallel, and one failing does not stop the others. Intermediates go
        to a temporary directory.
        """,
    )
    p_prep.add_argument("files", nargs="+", type=Path, metavar="FILE",
                        help="an .mp4 (or other video) or a .wav")
    p_prep.add_argument("--no-bleep", action="store_true",
                        help="skip steps 3 and 4: nothing is transcribed or bleeped")
    p_prep.add_argument("-j", "--jobs", type=_positive, default=None, metavar="N",
                        help="files to prep at once (default: all of them)")
    p_prep.add_argument("--keep-temp", type=Path, default=None, metavar="DIR",
                        help="keep the intermediates of each file in DIR/NAME")
    add_take_arguments(p_prep)
    add_detect_arguments(
        p_prep.add_argument_group("detection (not with --no-bleep)"),
        wordlist_default=None, wordlist_help="wordlist to bleep (default: "
        "audio.toml's [censor] wordlist, else the one podio ships)",
    )
    p_prep.set_defaults(func=_cmd_prep)

    p_master = command(
        "master",
        """
        master the NLE's export for publishing.

          FILE, e.g. EPISODE.mov exported with PCM audio
            1  compress  gain to -16 LUFS, then one gentle bus compressor
                         over the mix (2:1 above -18 dB)
            2  level     gain and a true-peak limiter to -16 LUFS integrated,
                         under -1 dBTP
            3  encode    picture copied, audio to 192 kbps AAC
          ──▶ FILE_mastered.mp4

        The picture is copied, so export a codec an mp4 carries (H.264).
        Export the audio as PCM: this then writes its only lossy encode.
        The encoded file is metered, and a miss of the target is reported.
        """,
    )
    p_master.add_argument("file", type=Path, metavar="FILE",
                          help="the NLE's export: a .mov (or other video)")
    p_master.add_argument("--out", type=Path, default=None,
                          help="output file (default: FILE_mastered.mp4)")
    p_master.add_argument("--no-compress", action="store_true",
                          help="no bus compressor: level and limit only")
    p_master.set_defaults(func=_cmd_master)

    p_censor = command(
        "censor",
        """
        bleep one file as it is.

          FILE, e.g. a clip, a bumper, a take already mixed elsewhere
            1  detect  transcribe (WhisperX), match the wordlist
            2  bleep   a tone over each word found, or over the stem in
                       it; every other sample is untouched
          ──▶ FILE_censored.mov (picture copied, 24-bit PCM)
              or FILE_censored.wav (24-bit, FILE's rate and channels)

        No chain, no leveling and no audio delay: for those, 'podio prep'.
        No rig or audio.toml is read; --wordlist is the only wordlist. Each
        span bleeped is listed with its time. To review the spans before
        any tone goes on, 'podio debug detect' and then 'podio debug bleep'.
        """,
    )
    p_censor.add_argument("file", type=Path, metavar="FILE",
                          help="any file ffmpeg can decode, with or without a picture")
    p_censor.add_argument("--out", type=Path, default=None,
                          help="output file (default: FILE_censored.mov for a "
                               "video, else FILE_censored.wav)")
    p_censor.add_argument("--freq", type=float, default=TONE_HZ,
                          help=f"the tone's frequency in Hz (default {TONE_HZ:g})")
    add_detect_arguments(
        p_censor.add_argument_group("detection"),
        wordlist_default=WORDLIST, wordlist_help="wordlist to censor against "
        "(default: the one podio ships)",
    )
    p_censor.set_defaults(func=_cmd_censor)

    p_init = command(
        "init",
        f"""
        write an {EPISODE_CONFIG} with every setting at its default.

          FILE... (default: the takes here) ──▶ {EPISODE_CONFIG} beside them

        Each take gets its rig, its audio delay and every stage of the rig,
        all commented out at the value the take gets without the file. A
        take with no rig of its name gets the rigs to choose from. The rigs
        are found as 'podio prep' finds them. Files podio wrote (NAME_prepped
        and the like) are not takes. An existing {EPISODE_CONFIG} is kept
        unless --force.
        """,
    )
    p_init.add_argument("files", nargs="*", type=Path, metavar="FILE",
                        help="the takes to configure (default: every take in "
                             "this directory)")
    add_rigs_argument(p_init)
    p_init.add_argument("--force", action="store_true",
                        help=f"write over an existing {EPISODE_CONFIG}")
    p_init.set_defaults(func=_cmd_init)

    p_tune = command(
        "tune",
        f"""
        set the chain of the take FILE, and write it to {EPISODE_CONFIG}.

          FILE, e.g. NAME.wav or NAME.mp4
            1  measure  the noise floor and the room, the level of the
                        speech and of the softest of it, the tone of the
                        voice, its "s", how even it is
            2  propose  a chain from those measures, for a take that has
                        no settings of its own yet
            3  compare  what do you hear? Then pairs of one excerpt, the
                        same but for one lever: which is better? Three
                        pairs set a lever, a fourth sets it against the
                        value it had. {tune.MOST_ANSWERS} answers at most
            4  accept   only then is anything written
          ──▶ [takes.NAME] in the {EPISODE_CONFIG} beside FILE: the
              settings that differ from the rig. Every other line of the
              file stays as it is, and the old file is {EPISODE_CONFIG}.bak

        podio tune FILE            at the keys: 1, 2, s (cannot tell),
                                   r (hear again), u (undo), l (another
                                   lever), f (finish), q (stop, go on later)
        podio tune FILE --auto     steps 1 and 2 only, then write: asks
                                   nothing and plays nothing
        podio tune FILE STEP [VALUE]
                                   one step, and one JSON object on stdout,
                                   for an agent: start [WORDS] | status |
                                   lever NAME | play | answer first|second|
                                   same | undo | accept | discard
        podio tune --guide         how an agent uses the steps

        {listed("The words for what is heard", COMPLAINTS)}
        {listed("The levers", LEVERS)}

        The measures leave a stage alone that the rig has set, and --auto
        refuses a take that has settings of its own: --force overrides both.
        A take with no rig of its name starts from the rig 'default'. The
        session is kept in .podio/tune/NAME beside FILE until it is
        accepted or discarded. A pair is played with ffplay.
        """,
    )
    p_tune.add_argument("file", nargs="?", type=Path, metavar="FILE",
                        help="the take: an .mp4 (or other video) or a .wav")
    p_tune.add_argument("step", nargs="?", choices=list(tune.STEPS), metavar="STEP",
                        help="one step of a session, for an agent")
    p_tune.add_argument("value", nargs="?", metavar="VALUE",
                        help="what the step takes: words, a lever, an answer")
    p_tune.add_argument("--auto", action="store_true",
                        help="set the chain from the measures and write it; "
                             "ask nothing")
    p_tune.add_argument("--guide", action="store_true",
                        help="print the instructions for an agent")
    p_tune.add_argument("--no-play", action="store_true",
                        help="render each pair and give its paths; play nothing")
    p_tune.add_argument("--save-rig", default=None, metavar="NAME",
                        help="with accept or --auto: also write the chain as "
                             "the rig NAME, in --rigs DIR or else in the "
                             f"user's rigs directory ({USER_CONFIG})")
    p_tune.add_argument("--force", action="store_true",
                        help="with --auto: replace the settings the take has, "
                             "and measure also what its rig has set; with "
                             "--save-rig: write over a rig that is there")
    add_take_arguments(p_tune)
    p_tune.set_defaults(func=_cmd_tune)

    p_devices = command(
        "devices",
        """
        list the microphones a bumper can be recorded from.

        Records nothing. Numbers this machine's capture devices so that
        'podio bumper --device N' can name one. The numbers shift when a
        device connects; the name printed beside each one does not.
        """,
    )
    p_devices.set_defaults(func=_cmd_devices)

    p_bumper = command(
        "bumper",
        """
        record an intro, outro or transition.

          microphone ──▶ ffmpeg capture ──▶ OUT, mono 48 kHz 24-bit

        Captured through OpenAL; on Linux, pulse or alsa if OpenAL finds
        nothing.

        Recorded raw, at the rate prep writes. To bring it to the takes'
        loudness: 'podio prep OUT --no-bleep'. Press q to stop. An existing
        OUT is kept unless --force.
        """,
    )
    p_bumper.add_argument(
        "out", nargs="?", default="bumper.wav",
        help="the file to record to (default: bumper.wav)",
    )
    p_bumper.add_argument(
        "--device",
        help="a number from 'podio devices', or a device name to pass straight "
             "to ffmpeg (default: the system's own choice)",
    )
    p_bumper.add_argument(
        "--force", action="store_true", help="record over an existing file"
    )
    p_bumper.set_defaults(func=_cmd_bumper)

    p_speech = command(
        "speech",
        f"""
        print where the speech of FILE starts and ends.

          FILE, e.g. a bumper as it was recorded, or prepped
            1  measure  the level of every 10 ms, over the whole band and
                        between {ffmpeg.VOICE_BAND_HZ[0]} Hz and {ffmpeg.VOICE_BAND_HZ[1]} Hz
            2  voice    the first and the last voiced sound: loud between
                        those two frequencies, where a breath and a click
                        are not
            3  edges    a consonant next to the voice, and the fall of the
                        last sound, are inside; a breath is outside
            4  handle   {speech.HANDLE_SECONDS * 1000:g} ms more on each side
          ──▶ JSON on stdout: {{"version": 1, "file": FILE,
              "speech": {{"start": S, "end": S}}}}, in seconds from the
              start of FILE; "speech": null when there is none

        Writes no file and changes none. No model: the same file gives the
        same answer. Made for one line by one speaker. A file with no
        speech but a steady noise is taken for speech from end to end.
        A file with no speech but a breath has the breath taken for speech.
        """,
    )
    p_speech.add_argument("file", type=Path, metavar="FILE",
                          help="any file ffmpeg can decode")
    p_speech.set_defaults(func=_cmd_speech)

    p_debug = command("debug", DEBUG_OVERVIEW)
    # STEP is suppressed from argparse's list, so it is named here instead.
    p_debug.usage = "podio debug [-h] STEP ..."
    sub = p_debug.add_subparsers(
        dest="step", required=True, metavar="STEP", help=argparse.SUPPRESS,
        prog="podio debug",
    )

    p_clean = command(
        "clean",
        """
        debug: clean and level each FILE, with no detection or bleep.

          1  measure  the noise floor: the 5th percentile of 100 ms
                      windows, so "floor+N" values in the chain can resolve
          2  chain    the rig's enabled stages, with audio.toml's overrides,
                      at 48 kHz
          3  level    gain and a true-peak limiter to -16 LUFS under -1 dBTP
          ──▶ NAME_cleaned.wav beside FILE, 24-bit, 48 kHz

        The rig and audio.toml are found as 'podio prep' finds them.
        """,
    )
    p_clean.add_argument("files", nargs="+", type=Path, metavar="FILE")
    p_clean.add_argument("--dry-run", action="store_true",
                         help="print the noise floor and resolved chain; write nothing")
    add_take_arguments(p_clean)
    p_clean.set_defaults(func=_cmd_clean)

    p_man = command(
        "detect",
        """
        debug: find the words to bleep in one file.

          1  transcribe  WhisperX: every word, with its timing (the first run
                         downloads the model)
          2  match       the wordlist's terms and phrases as whole words,
                         never substrings; its stems inside a word, on
                         their own letters; the allowlist is never matched
          3  adjust      drop spans under --min-confidence, shrink each edge
                         by --inset (not an edge inside a word), merge what
                         still overlaps
          ──▶ OUT (default manifest.json): the spans to bleep
          ──▶ NAME_transcript.json beside it, where NAME is OUT's name
              without _manifest: every word heard

        Renders no audio. next: read or edit the manifest, then
        'podio debug bleep'.
        """,
    )
    p_man.add_argument("audio", help="the audio to transcribe, e.g. a cleaned take")
    p_man.add_argument(
        "--out", default="manifest.json",
        help="the manifest to write (default: manifest.json)",
    )
    add_detect_arguments(
        p_man.add_argument_group("detection"),
        wordlist_default=WORDLIST, wordlist_help="wordlist to censor against "
        "(default: the one podio ships)",
    )
    p_man.set_defaults(func=_cmd_detect)

    p_bleep = command(
        "bleep",
        """
        debug: put the tone over every span of one file.

          1  decode   AUDIO at its own rate and channel count
          2  splice   a sine tone (1 kHz, --freq) at -19 dBFS RMS over each
                      span MANIFEST lists, crossed over with the take for
                      5 ms at each edge; every other sample is untouched
          ──▶ OUT (default censored.wav)

        OUT's extension picks the output: .wav is 24-bit audio; .mov or .mkv
        put the 24-bit audio back over AUDIO's video; anything else does the
        same but has to encode the audio to AAC.

        Nothing is transcribed: what the manifest lists is what gets bleeped,
        which is how a manifest edited by hand is rendered.
        """,
    )
    p_bleep.add_argument("audio", help="the audio to censor, e.g. a cleaned take")
    p_bleep.add_argument("manifest", help="the spans to bleep, from 'podio debug detect'")
    p_bleep.add_argument(
        "--out", default="censored.wav",
        help=f"output file (default: censored.wav). .wav and "
             f"{'/'.join(sorted(ffmpeg.PCM_CONTAINERS))} keep 24-bit PCM; "
             f"anything else has to encode the audio to AAC",
    )
    p_bleep.add_argument(
        "--freq", type=float, default=TONE_HZ,
        help=f"the tone's frequency in Hz (default {TONE_HZ:g})",
    )
    p_bleep.set_defaults(func=_cmd_bleep)

    p_mux = command(
        "mux",
        """
        debug: put a finished track over a video, as prep's last step does.

          VIDEO + AUDIO ──▶ picture copied, audio replaced ──▶ OUT

        OUT defaults to VIDEO_muxed.mov. .mov and .mkv hold the audio as
        24-bit PCM; anything else encodes it to AAC. OUT is as long as
        the picture: audio that ends first is followed by silence.

        Prep moves the audio by the take's audio_delay_frames, and this
        moves it only by --audio-delay-frames: give the rig's value to
        get the file prep writes. Nothing is mixed.
        """,
    )
    p_mux.add_argument("video", help="the source video (its picture is copied through)")
    p_mux.add_argument("audio", help="the audio to put over it, e.g. a censored take")
    p_mux.add_argument(
        "--out", default=None,
        help="output file (default: VIDEO_muxed.mov; .mov/.mkv hold 24-bit "
             "PCM, anything else encodes AAC)",
    )
    p_mux.add_argument(
        "--audio-delay-frames", type=int, default=0, metavar="N",
        help="hold the audio back N frames of the picture; negative brings "
             "it forward (default 0; prep uses the rig's audio_delay_frames)",
    )
    p_mux.set_defaults(func=_cmd_mux)

    p_norm = command(
        "normalize",
        """
        debug: decode any audio to 16 kHz mono wav.

          AUDIO ──▶ ffmpeg decode ──▶ OUT, 16 kHz mono

        Prep does not need this: detection hands audio to WhisperX
        undecoded. It is for listening to a file the way the ASR hears it.
        """,
    )
    p_norm.add_argument("audio", help="any file ffmpeg can decode")
    p_norm.add_argument(
        "--out", default="normalized.wav",
        help="the wav to write (default: normalized.wav)",
    )
    p_norm.set_defaults(func=_cmd_normalize)

    return parser


def main(argv=None) -> int:
    """Run one command. What a person can put right is one `error:` line.

    ValueError is what podio refuses: a file, a setting, a manifest.
    RuntimeError is what ffmpeg refused, with what it said. OSError is a file
    that is not there or cannot be written. Anything else is a fault in
    podio, and keeps its traceback.
    """
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, RuntimeError, OSError) as error:
        report(f"error: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
