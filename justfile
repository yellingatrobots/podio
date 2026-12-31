# Use these tasks in the source directory. Use podio itself in an episode.
blood := env_var_or_default("BLOOD", "blood")
podio := env_var_or_default("PODIO", "blood/out/podio")

# Show the tasks
default:
    @just --list

# Build the program from the working tree
build:
    cd blood && mkdir -p out && {{blood}} build podio.main --release -o out/podio

# Install the Nix package in your profile
install:
    nix profile install .

_probes: build
    cd blood && {{blood}} build podio.judge.main --release -o out/judge

# Run Blood unit and property tests and exercise the binaries with pytest
test: _probes
    cd blood && {{blood}} test --engine native --release
    cd blood && {{blood}} test --engine native --release --seeds 0:300
    PODIO_BINARY="$PWD/blood/out/podio" python -m pytest -q

# Compare with a16e909 on generated inputs (no microphone or speech models)
judge: _probes
    cd blood && PODIO_BINARY="$PWD/out/podio" python judge/run.py

# Examine the Blood and Python source and the tests
lint:
    cd blood && {{blood}} check && {{blood}} lint
    ruff check tests blood/hear.py blood/judge

# Detect and censor one recording. Example: just censor test_audio/profanity.m4a
censor audio out="censored.wav" model="base.en": build
    {{podio}} censor "{{audio}}" --out "{{out}}" --model "{{model}}"
    @echo "play it: ffplay {{out}}"
