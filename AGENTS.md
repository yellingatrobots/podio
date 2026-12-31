# podio: rules for agents

podio makes the raw recordings of a podcast ready for production. The words
and their exact meanings: `CONTEXT.md`. How to use it: `docs/guide.md`.
Decisions: `docs/adr/`. What is compared with the old program, and how:
`PORT.md`. `README.md` and `docs/guide.md` are written in ASD-STE100
Simplified Technical English; keep them in it.

## Commands

- `nix flake check -L`: build the program, run the Blood tests, lint, the
  quick judges and pytest against the installed program. It defines
  "working". Run it before any commit that is meant to stay.
- `just test`, `just lint`, `just judge` run the same against the working
  tree, inside `nix develop`. `just build` makes `blood/out/podio`.
- One judge, from `blood/`, after `just judge` has run once:
  `PYTHONPATH="$PODIO_REFERENCE" "$PODIO_JUDGE_PYTHON" judge/<name>.py`.

## Shape

- The program is Blood 0.0.26, pinned by `nix/`, in `blood/src/`. Python
  remains in two places only: `blood/hear.py`, the helper that runs the
  speech models (ADR 0008), and the pytest suite, which drives the built
  binaries and never imports program internals.
- The formatter (`blood/tools/format`) never touches strings or comments;
  the flake checks the whole workspace with it.
- Delivery loudness (-16 LUFS, -1 dBTP), the working rate (48 kHz) and the
  tone are fixed, not settings. The wordlist matches whole words, stems
  inside words, and the allowlist wins (`CONTEXT.md`).
- No new dependency, Blood or Python, without the assessment the
  engineering-mode skill asks for; a Python change also keeps `uv.lock`
  the one source of versions (ADR 0004).

## Verification

- The old program, pinned at `a16e909`, is a test input and nothing else:
  the `reference` flake input supplies it, and only the judges import it.
  Never weaken a judge, a tolerance or an assertion to get green; a wanted
  difference in behaviour is its own commit that says so, with the case
  that shows why.
- The bleep is judged to the last sample; commands are judged on decoded
  samples and frames, the JSON and TOML they write, both streams and the
  exit codes.
- No test records from a microphone or runs the speech models; capture and
  hearing use stand-ins. The one real-model check in `PORT.md` is run by
  hand, on a copy.
- Recordings under `~/sbox` and `~/creative` are read-only for agents:
  work on a copy in a temporary folder.
