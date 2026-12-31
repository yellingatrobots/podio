# Build podio in Blood and keep the speech models in Python

A change to the program must not change a cut, a tone or the level of a take.
We use Blood for the command and the audio decisions. Its types tell us which
functions can read files or start a process, and which errors they can give.
We keep WhisperX in Python because a different recognizer or a different
alignment of the letters can move a tone.

## Consequences

Blood uses ffmpeg to make a temporary mono WAV file at 16 kHz. `hear.py`
reads its samples and returns the words, the times of the letters and the
confidence values as JSON. It does not select the words to censor. The
separate process needs space for the WAV file, but commands such as `master`
and `speech` do not start Python.

Nix builds the command with Blood 0.0.26. It supplies ffmpeg and the Python
environment of [ADR 0004](0004-uv-lock-is-the-dependency-source.md). The
installation still needs the model libraries.

From 0.9.0, the Blood command is the only implementation in the tree.
The rigs, wordlist and tune guide live in `blood/data/` and are installed in
`share/podio/` beside `hear.py`.

The flake pins the Python program at `a16e909` as a test input. Keeping the
reference fixed prevents a change to both programs from hiding a regression.
`just judge` compares the commands, the files they write and the decoded samples
and frames. `nix flake check` runs the quick comparisons and tests the installed
command. See [PORT.md](../../PORT.md) for coverage and limits.
