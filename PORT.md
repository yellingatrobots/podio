# Blood cutover: coverage and limits

## Judging

`nix develop -c just judge` builds both release binaries, runs all 23 generated-input
judges and then pytest. `nix flake check` runs the fast subset below, pytest against
**the installed program**, Blood tests (including 300 seeds per property), lint and
a separate installed `prep` with no tools on PATH. `just test` in the shell runs
Blood and pytest against the working tree, without the differential comparison.

The non-flake `reference` input pins Python podio at `a16e909` and supplies its
own `uv.lock`. Only the differential processes import that source. The runner
checks its origin and compares `blood/data/` byte for byte with the reference.
`release.py` requires the exact 0.8.0 reference stamps and expects 0.9.0 only
in `--version` and prep comments. Pytest checks the new strings independently.
To investigate one judge from `blood/` after `just judge`:

```sh
PYTHONPATH="$PODIO_REFERENCE" "$PODIO_JUDGE_PYTHON" judge/chain.py
```

- Quick (`blood/judge/run.py`): `check` (pure functions and JSON), `arguments`,
  `capture`, `config`, `chain`, `episode`, `models`, `ffmpeg`, `tuning`, `sessions`,
  `tune`, `interrupt`, `links`, `stale`, `failures`, `commands`. The last runs both
  CLIs at the same path and checks every flag, status, both streams, files, decoded
  samples and video frames. Capture uses stand-ins only.
- Also in the full run: `clean` (including delivery), `profile_cases`, `pairs`,
  `drive`, `censor`, `prep`, `master`. The judges reuse the recorded tune seed,
  ignore generation times and allocation addresses, normalize temporary paths
  in failure reports and compare parallel progress lines without ordering them.

## Where the Python tests went

Left column: `tests/test_NAME.py` at cutover. Right column: Blood files in
`blood/src/` (omit `_tests.blood`), retained subprocess tests (`pytest`, same
name unless noted), and relevant judges. Pytest invokes `out/podio` or the
separate `out/judge` probe; neither uses the reference to compute its answers.

| Original | Destination and coverage |
|---|---|
| `adjust`, `text` | `adjust`, `text`: inset, interval union and labels, punctuation and Unicode; `check` |
| `wordlist`, `defaults` | `wordlist`, `defaults`: spelling, stems and character edges, allowlist, invalid rules, all shipped rigs and neutral defaults; installed check |
| `levels`, `deliver` | `levels`, `deliver`: references, amplitude, gain, limits, pass history; pytest `deliver` injects a meter that never settles |
| `speech`, `profile` | `speech`, `speech_edges`, `profile`: handles, joins, silence, partial windows, distances; pytest `profile`, `profile_cases` |
| `config`, `rigs`, `init` | `config`, `take`, `defaults`: search, merge, delays, overrides and errors; pytest `rigs`, `init`; `config`, `chain` |
| `stages`, `ffmpeg` | `stages`, `ffmpeg`: filters, validation, parsers, atomic publication; pytest for sample alignment, decoder and playback; `chain`, `ffmpeg` compare complete argv and renders |
| `bleep`, `censor` | `bleep`, `censor`, `detect`: phase, clipping, fades, channels, arbitrary chunks, paths, threshold; pytest for actual streams, decode/encode failures and audit files |
| `transcribe` | pytest fake alignments through `hear.py`, `manifest` for omitted characters, `models`; decoder selection now belongs to Blood, not a Python PATH context |
| `cli`, `capture` | `arguments`, `capture`, `listings`: flags, defaults, backends, selection and recording argv; pytest diagnostics, helper traceback and fake recording; `interrupt` |
| `levers`, `session` | `levers`, `session`, `search`: suggestions, settings, 200 searches per lever and 40 shuffle seeds; pytest `tune` for full undo and round trips; `sessions` |
| `episode` | `episode`: byte preservation, quoting, backup, no-op, refusal and complete rig writes; pytest `tune`, `episode` judge |
| `autotune`, `pairs`, `tune` | `autotune`, `pairs`, `interact`, `tune` and pytest: proposals, measured pairs, guide, terminal and step sessions, save and replay |
| `prep`, `master`, `end_to_end` | `prep`, `master` for thread allocation, paths and bus order; pytest for real codecs, sync, levels, failure cleanup and model requests; `failures`, `commands` |

## Verification gaps

No live capture, playback or inference in these runs. RNNoise's click test needs
`$RNNOISE_MODELS/lq.rnnn` and skips without it. Previous offline checks matched
97 aligned words and two complete takes; `models.py --real` and `real.py` are
opt-in, not part of this cutover. Help is fixed at 80 columns. Exact diagnostics
for arbitrary malformed TOML or session JSON and nonfinite stored profiles are
not established. The cutover checks ran on aarch64-linux. `nix flake check`,
with the quick judges, has since passed on Apple silicon macOS; the extended
judges have not run there. x86_64-linux was evaluated, not executed.
