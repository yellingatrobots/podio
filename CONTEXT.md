# Podio

The vocabulary for the audio passes on either side of the NLE timeline for a
*Yelling at Robots* episode. Prep cleans each take, brings it to delivery
loudness and censors it. Syncing and cutting belong to the NLE. Master brings
the NLE's export back to delivery loudness and encodes it to publish.

## Language

**Episode**:
One published show, recorded as a set of takes captured simultaneously.
_Avoid_: show, session

**Take**:
One speaker's recording of one episode, as a single file. Takes within an
episode are independently recorded and may differ in level, noise floor, and
duration.
_Avoid_: track, file, source, speaker

**Bumper**:
A short piece of audio recorded straight to disk for an episode — an intro, an
outro, a transition. Deliberately not a take: podio captures it from a
microphone rather than cleaning a recording someone else made. Recorded raw, at
the working rate; prepping it without the bleep brings it to delivery loudness
beside the takes.
_Avoid_: sting, ident, jingle, clip, intro

**Speech Bounds**:
Where the speech of a recording starts and where it ends, in seconds, with a
handle on each side so that no word is clipped. A breath or a click before the
first word or after the last is outside them; the first and the last consonant
are inside. Measured from levels, by no model, so one file always has the same
bounds. A recording can have none.
_Avoid_: trim points, VAD, silence detection, in and out

**Capture Device**:
A microphone, as ffmpeg addresses it — through OpenAL on every platform,
because it is the one capture path that does not drop buffers; on Linux, through
pulse or alsa only when OpenAL finds no device. Identified by name; the numbers `podio devices` prints are positions in a listing that changes
as devices come and go, so a name is what can be written down.
_Avoid_: input, source, mic, interface, channel

**Rig**:
A speaker's stable recording setup — the microphone and its consistent tonal
consequences, and the camera's audio delay. Belongs to the speaker across
episodes, and is deliberately distinct from the conditions a take was recorded
under. Found by its name: first among the rigs a podcast keeps for all its
episodes, in the directory the user's `config.toml` names, then among the rigs
podio ships. One shipped rig, `default`, belongs to no speaker: a neutral chain
with no audio delay. Prep uses it only when asked for by name; tune sets a
take with no rig of its name up from it, and names it for the take.
_Avoid_: profile, preset, setup

**Audio Delay**:
How many frames a take's audio is held back against its picture when podio
writes a video; negative brings it forward. Set by the rig, because a camera's
audio and picture fall out of sync by the same amount every episode.
_Avoid_: offset, sync, latency

**Conditions**:
Everything about a take that varies between episodes rather than persisting with
the rig — room tone, a fan, a hotel room on the road. Measured per take, never
assumed.
_Avoid_: environment, noise, room

**Prep**:
The whole pass on one source file: clean, level to delivery loudness, detect,
bleep, and put the audio back in the source's container. Every other step is an
intermediate of it, and runs on its own only to debug — except that `podio
censor` detects and bleeps a file that needs nothing else.
_Avoid_: process, run, finish, pipeline

**Cleaned Take**:
The output of the chain for one take, brought to delivery loudness but not yet
censored. An intermediate.
_Avoid_: clean track, processed file, mixed

**Censored Take**:
A cleaned take with every span in its manifest replaced by the tone, the tone
crossed over with the take at each edge. It has the channels of the cleaned
take. An intermediate: prep puts it back into the source's container. `podio
censor` writes one from a file it neither cleans nor levels, as
`NAME_censored.wav`, or `NAME_censored.mov` over a picture.
_Avoid_: final, master, bleeped file

**Prepped Take**:
What prep writes: `NAME_prepped.mov` for a video, its picture copied and its
audio 24-bit PCM, or `NAME_prepped.wav`. The file that goes to the NLE
timeline. As long as its picture, and it carries a comment that says whether
it was bleeped.
_Avoid_: final, master, output

**Export**:
What the NLE writes when the edit is done: one video with the mix of every
prepped take, bumper and anything else on the timeline. A `.mov` with PCM
audio, so that the master's encode is the only lossy one.
_Avoid_: mixdown, render, final cut

**Master**:
The pass on the export, and the file it writes: `NAME_mastered.mp4`, the
picture copied, the mix through the bus compressor and at delivery loudness,
the audio AAC. The file that is published.
_Avoid_: final, output, deliverable

**Bus Compressor**:
The one compressor the master puts over the whole mix, after a gain that
brings the mix to delivery loudness. Fixed, not a stage of any chain: it
evens out one speaker against another, which no rig can see.
_Avoid_: glue, mix compressor, limiter

**Stage**:
One named step of a chain, carrying its own parameters: a highpass, a gate, a
compressor. Each transforms audio and can be switched off without disturbing
the others. Detection and the bleep are steps of prep, not stages: no rig
lists them, and `--no-bleep` is what leaves them out.
_Avoid_: step, filter, effect, phase

**Chain**:
The ordered sequence of enabled stages applied to a take.
_Avoid_: pipeline, graph, filter string

**Delivery Loudness**:
-16 LUFS integrated under -1 dBTP: what every take and the master are brought
to, by one constant gain and a true-peak limiter, rendered again until it
settles. Fixed, not configurable.
_Avoid_: target loudness, LUFS target, working level, normalization

**Working Rate**:
48 kHz — the sample rate the chain runs at, and so the rate every cleaned and
censored take is written at. Fixed, not configurable: it is what video work
expects and the only rate `rnnoise` runs at. Every take is brought to it once,
before the chain.
_Avoid_: sample rate, target rate, project rate

**Noise Floor**:
The level of a take during the passages where nobody is speaking, estimated as
the 5th percentile of 100 ms windows: short enough to fit in the pauses of a
speaker who talks most of the time. Deliberately not the quietest moment in the
take — an edit or a dropout is silence, not room tone.
_Avoid_: silence, background, noise level

**Auto Value**:
A stage parameter expressed relative to something measured (`"floor+12"`)
rather than as a fixed number. How a chain adapts to conditions without being
re-tuned by hand. The noise floor is the only reference there is.
_Avoid_: dynamic, adaptive, computed

**Profile**:
What a raw take measures as, before any stage: its noise floor and its room,
the level of its speech and of the softest of it, the tone of the voice band
by band, how sharp its "s" is, how even it is, and where in it to listen.
Measured from levels, by no model, so one take always has the same profile. A
measurement of one take, where a rig is a setup kept across episodes.
_Avoid_: analysis, stats, fingerprint, measurements

**Reference Voices**:
The two voices a profile is set against: the tone, the "s" and the evenness
of the show's two hosts, each on a dynamic microphone held close, as the mean
of six raw takes that sound right. A yardstick, not a target: another kind of
microphone can measure far from them and be right, which is why an ear has
the last word.
_Avoid_: target curve, ideal, norm

**Tune**:
The pass that sets the chain of one take and writes it to that take's tables
in `audio.toml`: from the profile alone (`--auto`), or from the profile and
then by ear, one comparison at a time. Not part of prep: prep reads what tune
wrote.
_Avoid_: calibrate, optimize, train, auto-EQ

**Lever**:
One thing about the sound that is set by ear: one setting of one stage, or one
band of the equalizer, with two ends, a rest where it does nothing, and a
resolution. A stage has many settings; a lever is the one of them a person
can judge. At its rest a lever switches its stage or its band off.
_Avoid_: knob, parameter, control, slider

**Complaint**:
A word for what a person hears in a take (`muddy`, `uneven`, `choppy`), which
names the levers that mend it, the first one first. `echoey` names none, since
no stage takes an echo off; `nothing` leaves the choice to the profile.
_Avoid_: symptom, issue, problem, tag

**Excerpt**:
Eight seconds of a take, picked from its profile for what they show: the
room beside speech, typical speech, the loudest speech, the sharpest "s".
Each lever is judged on one of the four.
_Avoid_: clip, sample, snippet, preview

**Comparison**:
One excerpt through two chains that differ in one lever, as a pair of files
matched in loudness and heard in an order that is not told before the answer.
The answer is the first, the second, or no difference, which keeps the gentler
of the two. Three comparisons at most set a lever, and one more sets the value
found against the value the lever had.
_Avoid_: A/B test, trial, round, audition

**Tune Session**:
The work of tune on one take between its start and its accept or discard: the
list of what was heard, each lever picked and each answer, kept beside the
take. Where it stands is worked out from that list each time, so it can be
stopped, gone on with, and undone a step at a time, at the keys or by an agent
that sends single steps.
_Avoid_: run, wizard, state, job

**Candidate**:
The chain a tune session has come to so far, and the lines it would give the
take in `audio.toml`. Not in effect: prep reads it only once it is accepted.
_Avoid_: draft, preview, pending, proposal

**Detection**:
The step that turns a recording into a transcript and a manifest. The speech
models supply words, confidence and letter times. The wordlist and the rules
for adjusting spans decide which parts to censor. Detection does not change
the recording. Speech bounds and profiles do not use the speech models.
_Avoid_: transcription, bleep, speech bounds

**Wordlist**:
The configurable set of terms and stems to censor, with an allowlist of whole
words that must never be censored whatever else matches. A term matches a
whole word or a whole phrase, case- and punctuation-insensitive, never a
substring.
_Avoid_: blocklist, dictionary, banned words, filter

**Stem**:
A wordlist entry that matches inside a word, and whose own letters are all
that is censored: "shitbird" is heard as the tone and then "bird". The one
exception to whole-word matching, and so listed only when no word worth
keeping holds it. Wins over a term for the same word; loses to a phrase and
to the allowlist.
_Avoid_: prefix, root, substring, partial match

**Span**:
One region of a take to be censored — a start and an end, with the term that
matched, the surrounding text, and the confidence it was heard with. Timed
against the take, so it survives being reviewed and edited by hand. Spans
that overlap or touch are one span. A span of a stem covers the stem's
letters, not the word, and its edge inside the word is not moved inward.
_Avoid_: region, segment, cut, mute, hit

**Manifest**:
The spans for one take, as a file. An edit list, not audio — it can be read,
edited, and rendered with `podio debug bleep` without re-running detection.
Prep throws it away unless asked to keep its intermediates.
_Avoid_: EDL, censor list, cuts, spans file

**Transcript**:
Every word the speech models could time in a take, with its start, end and
confidence. The auditable record of why the manifest says what it says, and
the place to look when a word was missed. Letter times are used to find stems
but are not written to the transcript.
_Avoid_: captions, subtitles, ASR output

**Tone Level**:
The level of the tone that replaces a span: -19 dBFS RMS, three dB under
delivery loudness, so its peak sits at -16 dBFS. A censored passage is meant to
be unmistakable, not the loudest thing in the episode.
_Avoid_: bleep volume, amplitude, tone gain

**Analysis Sidecar**:
The per-take record of what prep measured and what every auto value resolved
to, kept among the intermediates. A record of a run, never an input to one.
_Avoid_: cache, lockfile, state
