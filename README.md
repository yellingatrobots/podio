# podio

Written in ASD-STE100 Simplified Technical English.

podio makes the raw recordings of a podcast ready for production. It cleans
each recording, sets it to the delivery loudness, and puts a tone on the
words to censor. After the edit, it masters the export of the video editor.

In: one file for each speaker, an `.mp4` (or other video) or a `.wav`.
Out: `NAME_prepped.mov` or `NAME_prepped.wav`, at -16 LUFS integrated and
below -1 dBTP, with less noise and with the tones. The audio is 24-bit PCM.

```
NAME.mp4 ──▶ chain (denoise, gate, EQ, compress) ──▶ -16 LUFS ──▶ transcribe
         ──▶ detect (word list) ──▶ tone on each span ──▶ NAME_prepped.mov

EPISODE.mov (the export) ──▶ gain ──▶ bus compressor ──▶ -16 LUFS
         ──▶ EPISODE_mastered.mp4 (picture copied, 192 kbps AAC)
```

```sh
podio prep foz.mp4 josh.mp4    # the two files at the same time
podio master episode.mov       # the export of the video editor
podio censor clip.mp4          # only the tones: no chain, no loudness change
podio init                     # write audio.toml: all the settings as comments
podio tune josh.wav            # set the chain of one take by ear
podio devices                  # the microphones
podio bumper intro.wav         # record a bumper
podio speech intro.wav         # show where the speech starts and ends
```

The video editor does the synchronization and the cuts. Export a `.mov` with
PCM audio from it. Then the AAC of the master is the only lossy encode of the
audio. Refer to
[ADR 0006](docs/adr/0006-podio-masters-the-nle-export.md).

## Set the chain of a take

`podio tune` sets the chain of one take and writes it to `audio.toml`. Use it
for a new speaker, or for a take that does not sound correct.

```sh
podio tune alex.wav --auto          # from the measurements only
podio tune alex.wav                 # from the measurements, then by ear
podio tune alex.wav start muddy     # one step, for an AI agent: JSON output
podio tune --guide                  # the instructions for the agent
```

podio measures the take: the noise floor, the level of the speech, the tone of
the voice, the sharpness of the "s". From the measurements it makes a first
chain. Then you tell it what you hear, for example `muddy` or `uneven`. For
each lever, podio plays one part of the take two times, with two values of
that lever and the same loudness. You tell it which version is better. Three
answers at most set one lever. One more answer compares the result with the
value before.

podio writes only when you accept. It changes only the tables of that take in
`audio.toml`, and it keeps the old file as `audio.toml.bak`. `--save-rig NAME`
also writes the chain as a rig for the subsequent episodes. Refer to the
[user guide](docs/guide.md), section 9, and to
[ADR 0007](docs/adr/0007-tune-sets-one-lever-at-a-time-by-ear.md).

## Documents

| Document | Contents |
|---|---|
| [User guide](docs/guide.md) | How to use podio: the steps, the configuration, all the stages, and all the commands. |
| [CONTEXT.md](CONTEXT.md) | The words of this project and their exact meanings. |
| [docs/adr/](docs/adr) | The records of the design decisions. |

To start immediately:

```sh
nix run github:yellingatrobots/podio -- --version
```

## Environment

`uv.lock` sets the version of each Python package. uv installs from it, and
the flake builds from it (with uv2nix), thus the two environments have the
same packages. Nix supplies only the interpreter, ffmpeg, and the tools.
Refer to [ADR 0004](docs/adr/0004-uv-lock-is-the-dependency-source.md).

```sh
nix develop            # ffmpeg, just, uv, ruff, python and the dependencies
just                   # shows the tasks
just test              # does the tests
just lint              # examines the source with ruff
nix flake check        # the tests, ruff, and the installed program
```

In the shell, `podio` is an editable installation of `src/`, thus `podio`
operates the working tree. Your changes are immediately in operation:

```sh
podio --help
nix develop ~/tech/podio -c podio prep foz.mp4   # from a directory of an episode
```

To add a dependency, do `uv add NAME` in the shell. uv changes `pyproject.toml`
and `uv.lock`, and direnv builds the shell again. If a Linux build then stops
because a `.so` library is not there, add the library to `fixups` in `flake.nix`.

The justfile has only the tasks of the repository (`test`, `lint`, `install`,
`censor`). Its recipes operate in the repository. For an episode, use `podio`.

`nix run` needs no clone, and the directory of the episode is independent of
the flake:

```sh
nix run github:yellingatrobots/podio -- devices
nix run /path/to/podio -- prep foz.mp4
```

The two dashes divide the options of nix from the options of podio.

podio is a package of this flake, thus a machine can install it declaratively.
On the machine of the author, a home-manager module in `~/etc` does this. On a
machine with no such configuration, `just install` does `nix profile install .`.
Do not use `just install` where the home-manager module supplies podio. The
copy in the profile hides the other copy on the `PATH`.

`$PODIO_FFMPEG` is in the build, thus podio always finds the correct ffmpeg. A
directory of an episode is outside the development shell, and the `ffmpeg` on
that `PATH` is the ffmpeg of the machine. WhisperX also uses the ffmpeg of
`$PODIO_FFMPEG`. If the file of `$PODIO_FFMPEG` is not there, podio uses the
ffmpeg on the `PATH` and tells you.

### Why the tests use one exact ffmpeg

podio reads the loudness and the window levels from the stderr text of ffmpeg.
A new format of that text can stop the parser. The version is not frozen: it
follows the nixpkgs input. But `tests/test_end_to_end.py` operates against that
exact binary during `nix flake check`. A change in the output of ffmpeg thus
stops the check.

The package is `ffmpeg-full`, because this build has the OpenAL capture device.
`podio bumper` records through it.

### Why OpenAL, and not avfoundation

podio records through the OpenAL capture device of ffmpeg on all platforms.

The usual method on macOS is `ffmpeg -f avfoundation -i ":0"`. This method
loses audio and gives no message. Its capture delegate keeps one buffer. When
the next buffer comes, the delegate releases the data that is still in the
first buffer (`libavdevice/avfoundation.m`, `didOutputSampleBuffer`). There is
no queue, and no option makes one. The option `drop_late_frames` applies to
video only.

Tests here measured a loss of 11 % to 17 % of each recording. The losses were
some milliseconds long and occurred many times each second. The samples on the
two sides of a loss become adjacent, and each of these points makes a click.
The clicks are not audible in a quiet room, but they are very audible when a
person speaks.

OpenAL reads through a ring buffer. It lost less than 0.1 % of the same
recordings.

OpenAL records 16-bit audio, and avfoundation records 32-bit float audio. A
complete 16-bit recording is better than a 24-bit recording with holes, and 16
bits are sufficient for speech. On Linux, `pulse` and `alsa` are alternatives.
They do not have this defect, and OpenAL can find no device on a machine with
no sound hardware.

### Without nix

uv uses the same `uv.lock` as nix, thus the packages are the same:

```sh
uv sync                # makes .venv from uv.lock
uv run podio --help
uv run pytest -q
uv tool install .      # puts podio on the PATH
```

uv cannot supply ffmpeg. Install an ffmpeg with the OpenAL capture device, or
set `PODIO_FFMPEG` to the path of one. The lock has three platforms: macOS on
Apple silicon, and Linux on aarch64 and x86_64. On Linux, torch is the CPU-only
build, thus `--asr-device cuda` does not operate.

There is one environment and one interpreter (Python 3.12, in
`.python-version`). WhisperX is a necessary
dependency (approximately 1.1 GB, mostly torch), because the censor function is
part of the pass. The first detection downloads the model data, approximately
500 MB: 141 MB for the default `base.en` and 361 MB for the alignment model.
Subsequent detections do not use the network.

## Design notes

- **One owner of ffmpeg.** `ffmpeg.py` is the only module that starts an
  external process. It uses files and command lines. The other modules use
  samples and values.
- **The ASR is injected.** `detect.transcribe_and_detect` depends on the
  `Transcriber` protocol, not on WhisperX. podio imports WhisperX only when it
  is necessary, thus the core and its tests operate without torch.
- **A pure core.** Normalization (`text.py`), the match of the words
  (`wordlist.py`), the adjustment of the spans (`adjust.py`), the levels
  (`levels.py`), and the tone (`bleep.bleep_pcm`) are pure functions. Their
  tests do not use audio or a model.
- **A stem gets the tone on its letters only.** A term is a full word, and
  the tone goes on the full word. A stem is a part of a word, and the tone
  goes only on the letters of the stem: "shitbird" becomes a tone and then
  "bird". WhisperX gives the time of each letter. If a word has no letter
  times, the tone goes on the full word.
- **The speech bounds use no model.** `speech.speech_bounds` is a pure
  function of the levels of 10 ms windows, thus one file always gives the
  same bounds. The voice between 100 Hz and 1 kHz finds the speech, because
  a breath and a click are weak there. Refer to the guide, section 10.
- **The manifest has no audio.** Detection makes an edit list. A different step
  reads that list and makes the audio.
- **One gain change and a limiter.** podio brings each take, and the master,
  to -16 LUFS with one constant gain and a true-peak limiter. It does not use `loudnorm` —
  refer to [ADR 0002](docs/adr/0002-static-gain-match-instead-of-loudnorm.md).
- **One file, one process.** `prep` examines all the files before it starts.
  Then each file goes through its own process, and a failure of one file does
  not stop the other files. The intermediate files are in a temporary
  directory.
- **All the settings are examined first.** Before `prep` starts, it reads the
  rig, the `audio.toml` and the word list of each file, and it makes each
  stage. An unknown key, a value that ffmpeg does not accept, or an RNNoise
  model that is not there stops the command before the first file.
- **A rig is found by its name in an ordered list of directories.** `Rigs`
  holds the list, and the first directory that has the rig supplies it. The
  directory of the user is before the included rigs, thus a podcast keeps its
  rigs in one location for all its episodes. `--rigs` gives a list of one
  directory. The file `config.toml` in `$XDG_CONFIG_HOME/podio` names the
  directory of the user. Refer to the guide, section 5.
- **A session of `podio tune` is a list of events.** `session.py` holds what
  the person hears, the levers that they select, and their answers. It
  calculates the chain and the subsequent comparison from that list each
  time. Thus `undo` removes the last event, and a session that stopped
  continues from its file. The keys (`interact.py`) and the steps for an
  agent use the same functions of `tune.py`.
- **The levers and the words are tables.** `levers.py` has one entry for each
  lever, with its range and the setting that it changes, and one entry for
  each word that a person uses for a problem. The guide for the agent and the
  help text read these tables.
- **A comparison has one difference.** `pairs.py` puts one part of the take
  through two chains that are different in one lever. One constant gain
  brings each version to the same loudness, and there is no limiter. The
  order of the two versions is random, and podio does not show it before the
  answer.
- **Only the lines of one take change.** `episode.py` replaces the tables of
  one take in `audio.toml` and keeps all the other bytes. Then it reads the new
  text. If the new text does not have the same contents as the old text for
  all the other tables, podio writes nothing.
- **A complete file or no file.** podio writes an output file with a temporary
  name and gives it its name only when it is complete. A failure does not
  leave a part of a file. The recording of `podio bumper` is the only
  exception.
- **The audio stays in the pipe.** The tone step sends the take from one
  ffmpeg process to a second one in small blocks. podio does not hold a full
  take in memory, and the number of channels does not change.
- **The version is in one file.** `src/podio/__init__.py` holds `__version__`,
  and hatchling and `flake.nix` read it from there.

## Example — episode 16

A fan was in operation during the recording of Foz. It was not in operation
during the recording of Josh. The two microphones were the same class.

```
foz    floor  -58.8 dB
josh   floor  -79.5 dB
```

Foz used `afftdn` and `gate`. Josh used neither of them. The noise floor of Foz
went from −58.8 dB to −93.3 dB. This episode used the earlier working level of
−24 LUFS. Now each take goes to −16 LUFS.

## Not yet built

- podio has no phonetic protection for the words that the ASR does not identify
  correctly. This is the primary risk of a missed word.

## License

Copyright (C) 2026 Joshua Reynolds

podio is free software. You can give it to other persons and change it. The
conditions are those of the GNU Lesser General Public License, version 3 or
(if you prefer) a later version. The Free Software Foundation publishes this
license.

podio has NO WARRANTY, and no implied warranty of MERCHANTABILITY or FITNESS
FOR A PARTICULAR PURPOSE. Refer to the license for the details.

The text of the license is in [COPYING.LESSER](COPYING.LESSER). It adds
permissions to the GNU General Public License, version 3, and that text is in
[COPYING](COPYING). The identifier of the license is `LGPL-3.0-or-later`.

- A different program can use podio and have a different license.
- If you change podio and give the changed version to other persons, you must
  give them the source of the changed version with this license.
- You must keep the notice of copyright and the two license files in all
  copies.

The versions before 0.8.0 had the MIT license. That license stays in
operation for those versions.
