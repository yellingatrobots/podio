# podio tune: a guide for an agent

You set the audio chain of one podcast take for a person. You send one step
at a time. podio keeps the session on disk and gives one JSON object for
each step. The person listens and tells you what they hear. If you can hear
audio yourself, you can also judge the pairs yourself.

Nothing changes in `audio.toml` before the step `accept`.

## Can you hear?

Say first to the person which of these is true:

- You cannot hear audio. Then the person is the only judge. Use `play`, ask
  which of the two is better, and send their answer. Do not make an answer
  up. Do not choose from the numbers in the JSON.
- You can hear audio files. Then read `pair.first` and `pair.second` and
  judge them as the section "Judge a pair" tells you. Tell the person each
  answer you give. The person can use `undo`.

## The steps

Each step is one command. `FILE` is the take, for example `josh.wav`.

```
podio tune FILE start WORDS      measure the take and open a session
podio tune FILE status           show where the session stands
podio tune FILE lever NAME       start to set one lever
podio tune FILE play             play the pair: first, then second
podio tune FILE answer first     the first of the pair is better
podio tune FILE answer second    the second of the pair is better
podio tune FILE answer same      no difference is heard
podio tune FILE undo             take back the last step
podio tune FILE accept           write the result to audio.toml
podio tune FILE discard          end the session and write nothing
```

Add `--no-play` to `play` when nobody listens at this machine: the pair is
then rendered only. Each step that has a pair gives its paths in the JSON.

A step that cannot be done prints one line that starts with `error:` on
stderr, prints no JSON, and exits with 1. The line tells you what to do.

## The loop

1. Ask the person what they hear in the take. Turn their words into the
   words of the section "What is heard". Use `nothing` if they have no
   complaint.
2. `start WORDS`, with commas between the words: `start muddy,uneven`. This
   takes up to one minute for a long take. Read `proposed`: these are the
   settings that podio made from its measurements, with the reason for each.
   Read `warnings` and `notes` and tell them to the person.
3. `state` is `choosing`. `suggested` has the levers for what was heard, the
   most useful one first. Send `lever NAME` with the first one.
4. `state` is `comparing`. Use `play`, or listen to the two files. Send
   `answer first`, `answer second` or `answer same`.
5. Do step 4 again until `state` changes. A lever takes three pairs at most.
   Then `state` is `confirming`: the pair is the value that was found
   against the value before. Answer it as in step 4. If the old value is
   better, the lever keeps the old value. If the value that was found is
   the value before, there is no such pair, and `state` is `choosing` or
   `finished` immediately.
6. `state` is `choosing` again, with the levers that are left. Go to step 3.
7. `state` is `finished` when no lever is left, or after 12 answers. More
   answers than 12 make the ear tired. You can still send `lever NAME` if
   the person asks for one.
8. Show `changes` to the person. If they agree, send `accept`. If not, send
   `discard`.

You can send `lever NAME` at any time to go to a different lever. The lever
that you leave keeps the value it had. You can send `accept` at any time:
it writes the chain as it is then.

A session stays on disk until `accept` or `discard`. If you stop, `status`
shows where it stands. If the take, its `audio.toml` or its rig changes
during a session, the next step is refused: send `discard` and start again.

## What the JSON has

- `state`: `choosing`, `comparing`, `confirming`, `finished`, `accepted` or
  `discarded`.
- `next`: the steps that are possible now.
- `heard`: the words the session was started with.
- `notes`: things to tell the person, for example that no stage removes an
  echo.
- `suggested`: the levers that are left for what was heard.
- `lever`: the lever of the pair: `name`, `purpose`, `harm` (what you hear
  when it is too strong), `unit`, and `between` (the two values of the pair,
  the smaller number first).
- `pair`: `first` and `second` (the paths of two wav files), `excerpt` (the
  part of the take they are from) and `loudness_difference_lu`.
- `told`: after an answer, what the pair was: the value of `first`, the
  value of `second`, and the value that was kept.
- `answers` and `answers_left`.
- `measurements`: the profile of the take, with the reference voices.
- `proposed`: what podio set from the measurements at the start.
- `warnings`: for example that the take is clipped.
- `changes`: each setting that is different from the take's settings now.
- `candidate`: a file with the lines that `accept` writes for the take.

After `accept`, the JSON has `wrote` (the path of `audio.toml`, or null if
the file was correct already), `backup` (the path of the old file, or null)
and `rig_written` (the path of the rig, or null).

The JSON does not tell you which of the pair has which value before you
answer. This is on purpose: a listener who knows prefers what they expect.
Do not try to find it out. `told` tells you after the answer.

## Judge a pair

The two files are the same excerpt of the take through two chains. Only one
lever is different. The two have the same loudness, so a louder one is not
better.

- Listen to the thing the lever changes. `lever.purpose` tells you what it
  is. `lever.harm` tells you what you hear when it is too strong.
- Prefer the version in which the fault is gone and the harm is not there.
- If you hear no difference, answer `same`. podio then keeps the gentler
  value. A change that nobody hears is not worth its risk.
- `pair.excerpt.purpose` tells you what the excerpt was chosen for: `room`
  has a pause and the speech next to it, `typical` has speech at the usual
  level, `loudest` has the loudest speech, `ess` has the sharpest "s".
- If the person says something that is not about the lever of the pair,
  finish the pair first. Then go to the lever for what they said.

## What is heard

Turn what the person says into one or more of these words. A person does
not use these words exactly. "Woolly", "thick" and "like under a pillow"
are `muddy` or `dull`. Ask the person if you are not sure.

{{words}}

If no word is right, use `lever NAME` with the lever that is nearest to
what the person describes.

## The levers

Each lever is one setting of one stage. At its rest a lever does nothing,
and its stage or its band of the equalizer is off.

{{levers}}

`gate_threshold` does nothing while the gate is off. Set `gate_depth` first.

## Other commands

- `podio tune FILE --auto` asks nothing. It measures the take, sets the
  chain from the measurements, writes `audio.toml` and prints the reasons.
  Use it when nobody can listen. It refuses a take that has settings of its
  own, because a person can have set them by ear: go on from them with
  `start`. Add `--force` only when the person says to replace them.
- `--save-rig NAME` with `accept` or `--auto` also writes the chain as the
  rig `NAME`, for later episodes with the same voice and microphone. A rig
  that exists is replaced only with `--force`.
- `--rig NAME` sets the rig that the take starts from. A take with no rig
  of its name starts from the rig `default`.
- After `accept`, the old file is `audio.toml.bak`. `podio debug clean FILE`
  writes the take through the new chain, so that the person can hear all of
  it.
