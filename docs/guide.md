# podio user guide

This guide gives the steps to make the recordings of one podcast episode ready
for production. For the design of the tool and for the development steps, read
the [README](../README.md).

## 1. Words in this guide

| Word              | Meaning                                                               |
| ----------------- | --------------------------------------------------------------------- |
| take              | One recording. It has one speaker and one episode.                    |
| prep              | The full procedure on one take. The command is `podio prep`.          |
| prepped take      | The output of prep. It is ready for the video editor.                 |
| export            | The file that the video editor writes when the edit is complete.      |
| master            | The output of `podio master`. It is the file to publish.              |
| rig               | A file with the stable setup of one speaker. It has all the stages.   |
| setting           | One key and its value in a rig or in `audio.toml`.                    |
| stage             | One step in the chain. The gate is an example.                        |
| chain             | The sequence of stages. podio applies the chain to each take.         |
| delivery loudness | −16 LUFS integrated, with peaks below −1 dBTP.                        |
| noise floor       | The level of the quiet parts of a take.                               |
| span              | A start time and an end time. podio puts a tone on this part.         |
| term              | A word or a phrase in the word list. The tone goes on all of it.      |
| stem              | A part of a word in the word list. The tone goes only on this part.   |
| manifest          | A JSON file with all the spans of one take.                           |
| transcript        | A JSON file with each word of a take and its times.                   |
| bumper            | A recorded introduction, transition, or end message.                  |
| speech bounds     | The time where the speech of a recording starts, and where it ends.   |
| lever             | One setting that you change by ear. Each lever is in one stage.       |
| comparison        | Two versions of one part of a take. Only one lever is different.      |
| candidate         | The chain that `podio tune` made, before you accept it.               |

## 2. Install podio

You can use podio without an installation. Use this command:

```sh
nix run github:yellingatrobots/podio -- devices
```

The two dashes divide the options of nix from the options of podio.

To install podio on a machine that has no nix configuration, use this command in
the directory of the source:

```sh
nix profile install .
```

The Nix package includes the Blood command, ffmpeg and the Python environment
for the speech models. You do not have to install Python or ffmpeg separately.
Only detection starts Python. For example, `podio prep --no-bleep` does not.
Without nix, follow the steps in the [README](../README.md#without-nix).

Only detection needs the model data of WhisperX. The first detection downloads
approximately 500 MB: 141 MB for the transcription model `base.en` and 361 MB
for the alignment model. Subsequent detections do not use the network.

To show the version, use this command:

```sh
podio --version
# podio 0.9.0
```

## 3. Prepare an episode

Do these steps in the directory of the episode.

1. Put one file in the directory for each speaker. Use the name of the speaker,
   for example `foz.mp4` and `josh.mp4`. A file can be a video or a `.wav`.
2. Use this command:

   ```sh
   podio prep foz.mp4 josh.mp4
   ```

podio does these steps on each file:

1. It applies the chain of the rig to the audio, at 48 kHz.
2. It sets the audio to the delivery loudness: −16 LUFS, peaks below −1 dBTP.
3. It transcribes the audio and finds the words of the word list.
4. It puts a tone on each word that it found.
5. It writes the audio into a new file. In a video, it moves the audio by the
   `audio_delay_frames` of the rig.

podio writes one file for each input:

| Input      | Output             | Contents                                         |
| ---------- | ------------------ | ------------------------------------------------ |
| `NAME.mp4` | `NAME_prepped.mov` | The same picture, and the audio as 24-bit PCM.   |
| `NAME.wav` | `NAME_prepped.wav` | The audio, 24-bit, 48 kHz.                       |

A prepped video is always a `.mov` file, because a `.mov` file can contain PCM
audio. PCM audio has no loss. The audio has the same number of channels as
the source. The prepped video has all the frames of the source. If the audio
is shorter than the picture, the end of the video has no sound.

Each prepped file has a comment that tells you if podio put tones on it. To
read the comment, use this command:

```sh
ffprobe -v error -show_entries format_tags=comment foz_prepped.mov
```

The comment has the version of podio, and then `3 span(s) bleeped` or
`not bleeped`.

Import the prepped files into the video editor. Do not change their loudness.
When the edit is complete, master the export. Refer to section 11.

If a `NAME.wav` is in the same directory as `NAME.mp4`, podio uses the audio of
the `.wav` file and the picture of the `.mp4` file. podio does not synchronize
them. The two files must start at the same time.

podio examines all the files and all their settings before it starts. podio
stops and writes nothing in these conditions:

- A file is not there.
- podio cannot find the rig of a file.
- A rig, an `audio.toml`, or a word list has a key or a value that is not
  correct.
- A stage needs an RNNoise model that is not there.

Then podio does the files at the same time. If one file fails, podio completes
the other files, and then it gives an error message. podio does not write a
part of a file. If a prepped file from an earlier operation is there, podio
does not change it, and it tells you that the file is old.

| Option            | Function                                                   |
| ----------------- | ---------------------------------------------------------- |
| `--no-bleep`      | Do not transcribe and do not put tones on the audio.       |
| `-j N`            | Do N files at the same time. The default is all the files. |
| `--keep-temp DIR` | Keep the intermediate files of each take in `DIR/NAME`.    |

The intermediate files are in a temporary directory. podio deletes them when it
completes. To examine them, use `--keep-temp`.

## 4. The episode file

podio finds the rig with the name of the file: `foz.mp4` uses the rig `foz`.
If this is correct, an episode file is not necessary.

To use a different rig for all the files of one command, use `--rig`:

```sh
podio prep intro.wav --rig josh --no-bleep
```

`--rig` replaces the rig of `audio.toml` and the rig with the name of the
file. The other settings of `audio.toml` stay in operation.

Put an `audio.toml` file in the directory of the files to change the settings
for one recording. To make the file, use this command in that directory:

```sh
podio init                  # all the takes in this directory
podio init intro.wav        # only this file
```

The file has all the settings of each take. These are the rig, the audio
delay, and all the stages of the rig. Each setting is a comment. Its value is
the value that the take gets without the file. If a take has no rig of its
name, the file shows a list of the rigs.

To change a setting:

1. Remove the `# ` at the start of the table of the setting.
2. Remove the `# ` at the start of the setting.
3. Change the value.

`podio init` does not write over an `audio.toml`. To write over it, use the
`--force` option.

This is an example of an `audio.toml` with changes:

```toml
[censor]
wordlist = "words.toml"        # for all the takes

[takes.foz]
rig = "foz_dji"                # a different rig for foz.mp4

[takes.foz.afftdn]             # a fan was in operation in this episode
enabled = true

[takes.foz.censor]
wordlist = "foz_words.toml"    # for foz.mp4 only
```

| Key                             | Default              | Function                                 |
| ------------------------------- | -------------------- | ---------------------------------------- |
| `censor.wordlist`               | the included list    | A different word list.                   |
| `takes.NAME.rig`                | the name of the file | The rig file to use.                     |
| `takes.NAME.audio_delay_frames` | the rig              | A different audio delay for one take.    |
| `takes.NAME.censor.wordlist`    | the episode value    | A different word list for one take.      |
| `takes.NAME.STAGE`              | the rig              | A change to one stage for one take.      |

`NAME` is the name of the file without the extension. Only the stages in the
rig are available. podio gives an error message for an unknown stage, for an
unknown key, and for a value that ffmpeg does not accept. The message gives the
file, the table, and the key.

## 5. Make a rig for your voice

A rig holds the stable setup of one speaker: the microphone, the room, and the
usual tone. The tool includes the rigs `foz` and `josh` of its authors, and
the rig `default`.

The rig `default` is for no specified speaker. It has all the stages, each
setting has the default value of its stage, and it sets no audio delay.
`podio prep` does not use it automatically: a file with no rig of its name
stays an error. To use it, give its name:

```sh
podio prep alex.mp4 --rig default
```

`podio tune` can make a rig from a recording of the speaker. It starts from
the rig `default`, and you do not write a file. Refer to section 9.

To make a rig manually:

1. Make the directory `~/.config/podio/rigs`. This is the directory of your
   rigs.
2. Copy the included rig `default.toml` into it. Use the name of the speaker,
   for example `alex.toml`. The included rigs are in `blood/data/rigs/` in
   the source and `share/podio/rigs/` in the package.
3. Change the values. Refer to section 6 for each stage.

podio looks for a rig in the directory of your rigs first, and then in the
included rigs. Thus all the episodes of your podcast use the same rigs, and a
rig of yours replaces the included rig that has the same name.

To keep your rigs in a different directory, write the directory in the file
`~/.config/podio/config.toml`:

```toml
rigs = "~/podcast/rigs"
```

| Value of `rigs`      | Directory                                           |
| -------------------- | --------------------------------------------------- |
| starts with `/`      | That directory.                                     |
| starts with `~`      | A directory in your home directory.                 |
| a different value    | A directory in the directory of `config.toml`.      |
| the key is not there | `~/.config/podio/rigs`, if that directory is there. |

`rigs` is the only key of this file. podio gives an error message if the file
has a different key, or if the directory is not there. If the environment
variable `XDG_CONFIG_HOME` is set, podio uses the directory
`$XDG_CONFIG_HOME/podio` and not `~/.config/podio`.

To use only one directory for one command, use the `--rigs` option:

```sh
podio prep alex.mp4 --rigs ./my_rigs
```

Then podio reads the rigs of that directory only. It does not read
`config.toml`, the directory of your rigs, or the included rigs. That
directory must have one file for each take, or for each rig that `audio.toml`
names.

A rig can also set `audio_delay_frames` before its stages. Use it when the
audio and the picture of the camera are not synchronized:

```toml
audio_delay_frames = 4   # the audio is 4 frames before the picture
```

A positive value moves the audio later. A negative value moves the audio
earlier. podio gets the frame rate from the video. podio does not move the
audio of a `.wav` output, because it has no picture. The rigs `josh` and
`josh_dji` set 4. If you use a different camera for one episode, set
`[takes.josh] audio_delay_frames = 0` in `audio.toml`.

A rig has only two keys: `audio_delay_frames` and the `[[stage]]` tables. podio
gives an error message for a different key.

A rig has all the stages, and it sets `enabled = false` for the stages that
are not usually necessary. Keep this rule: a rig holds what does not change,
and `audio.toml` holds what changes with one recording.

## 6. The stages

The chain is always in this sequence:

```
highpass → afftdn → rnnoise → gate → eq → compressor → deesser
```

After the chain, podio sets the take to -16 LUFS integrated with one constant
gain, and a true-peak limiter keeps the peaks below -1 dBTP. The limiter
decreases the loudness a little. Thus podio adds the difference to the gain
and does the two steps again, until the result is within 0.2 LU.

A stage has an `enabled` key. All levels are in dB. A dB value can also be a
measured value: `"floor+12"` is 12 dB more than the noise floor of that take.
Only `floor` is available as a reference.

To find the noise floor, podio measures the level of each 100 ms of the take.
The noise floor is the level that 5 % of these parts are below. A part of
100 ms goes into the short pauses of a person who speaks most of the time,
thus the value is the level of the room and not the level of quiet speech.
podio ignores the parts that are digital silence.

### highpass

Removes low-frequency noise: rumble, plosives, and proximity effect.

| Key | Default | Unit |
| --- | ------- | ---- |
| `f` | `80`    | Hz   |

### afftdn

Removes constant noise, for example a fan, an air conditioner, or traffic. Use
this stage before `rnnoise`, because it does not damage the sound of laughter.

| Key              | Default   | Unit                      |
| ---------------- | --------- | ------------------------- |
| `noise_floor_db` | `"floor"` | dB, limited to −80 to −20 |
| `reduction_db`   | `12`      | dB                        |
| `track_noise`    | `true`    | true or false             |

### rnnoise

Removes noise that `afftdn` cannot remove. This stage makes a decision between
voice and other sounds, thus it can damage the sound of laughter.

| Key     | Default | Unit                                          |
| ------- | ------- | --------------------------------------------- |
| `model` | `"lq"`  | `lq` for room noise, `bd` for equipment noise |

For this stage, the RNNoise model files are necessary. Set the environment variable
`RNNOISE_MODELS` to the directory of the `.rnnn` files, or give the directory
with the `--rnnoise-models` option. If podio cannot find the file, it gives an error
message with the full path.

### gate

Decreases the level between the phrases.

| Key            | Default      | Unit  |
| -------------- | ------------ | ----- |
| `threshold_db` | `"floor+12"` | dB    |
| `range_db`     | `-40`        | dB    |
| `ratio`        | `6`          | ratio |
| `attack_ms`    | `5`          | ms    |
| `release_ms`   | `250`        | ms    |

### eq

Changes the tone. Each band is one filter. A band has three keys: `f` in Hz,
`width` as a Q value, and `gain_db` in dB. A positive gain increases the band.
A negative gain decreases it.

| Key       | Default |
| --------- | ------- |
| `enabled` | `false` |
| `bands`   | empty   |

This example decreases the low-middle frequencies and increases the high
frequencies. The sound becomes less dull:

```toml
[[stage]]
name = "eq"
enabled = true
bands = [
  { f = 250,   width = 1.2, gain_db = -3 },
  { f = 3500,  width = 0.9, gain_db = 2.5 },
  { f = 10000, width = 0.7, gain_db = 2 },
]
```

In `audio.toml`, write the same stage as a table of the take:

```toml
[takes.josh.eq]
enabled = true
bands = [ { f = 250, width = 1.2, gain_db = -3 } ]
```

### compressor

Decreases the difference between the loud parts and the quiet parts. This is
the only stage that must change the dynamics.

| Key            | Default | Unit  |
| -------------- | ------- | ----- |
| `threshold_db` | `-18`   | dB    |
| `ratio`        | `3`     | ratio |
| `attack_ms`    | `5`     | ms    |
| `release_ms`   | `60`    | ms    |

### deesser

Decreases the sharp "s" sounds. This stage is after the compressor, because the
compressor increases these sounds.

| Key             | Default | Range                                                |
| --------------- | ------- | ---------------------------------------------------- |
| `intensity`     | `0.4`   | 0 to 1. The quantity of the decrease.                |
| `frequency`     | `0.5`   | 0 to 1. 0 is the lowest frequency, 1 is the highest. |
| `max_reduction` | `0.5`   | 0 to 1. The maximum decrease.                        |

If the "s" sounds are sharp, increase `intensity` in steps of 0.1. If the full
voice becomes dull, do not increase `intensity` more. Increase `frequency` to
0.55 or 0.60, because then the stage examines a higher band.

## 7. Censor the words

`podio prep` censors each take after it sets the loudness. To prepare a take
and not censor it, use `--no-bleep`.

### Censor one file only

To put tones on a file and do nothing more, use `podio censor`. Use it for a
clip, a bumper, or a file that another tool cleaned:

```sh
podio censor clip.mp4               # writes clip_censored.mov
podio censor intro.m4a              # writes intro_censored.wav
podio censor intro.m4a --out a.wav  # writes a.wav
```

podio does these steps on the file:

1. It transcribes the audio and finds the words of the word list.
2. It puts a tone on each word that it found. It does not change the other
   samples.

`podio censor` does not apply a chain, does not change the loudness, and does
not move the audio. It does not read a rig or an `audio.toml`. The word list is
the included list, or the file of `--wordlist`.

A file with a picture becomes a `.mov` file with the same picture and 24-bit
PCM audio. A file with no picture becomes a 24-bit `.wav` file with the rate
and the channels of the source. podio shows the time and the term of each span
that it censored.

To examine the spans before podio puts the tones on the file, use
`podio debug detect` and then `podio debug bleep`. Refer to the next
subsection.

### The manifest

A span in the manifest has this form:

```json
{
  "start": 12.34,
  "end": 12.71,
  "term": "fuck",
  "source_text": "Fuck!",
  "confidence": 0.98,
  "start_inside_word": false,
  "end_inside_word": false
}
```

`term` is the term or the stem that podio found. `source_text` is the word
that the speaker said. `start_inside_word` and `end_inside_word` are `true`
when that end of the span is in the middle of a word. This occurs with a stem.
When you change a manifest, only `start` and `end` are necessary. `end` must
be more than `start`, or podio gives an error message.

To correct a manifest, do these steps:

1. Prepare the take with `--keep-temp`:

   ```sh
   podio prep foz.wav --keep-temp kept
   ```

2. Change the times, or remove a span, in `kept/foz/foz_manifest.json`.
3. Put the tones on the cleaned take again:

   ```sh
   podio debug bleep kept/foz/foz_cleaned.wav kept/foz/foz_manifest.json --out foz_prepped.wav
   ```

4. For a video, put the audio on the picture:

   ```sh
   podio debug mux foz.mp4 foz_prepped.wav --out foz_prepped.mov
   ```

   `podio debug mux` does not read the rig. If the rig has an
   `audio_delay_frames`, give the same value. The rig `josh` sets 4:

   ```sh
   podio debug mux josh.mp4 josh_prepped.wav --out josh_prepped.mov --audio-delay-frames 4
   ```

### The word list

The included word list is `blood/data/wordlist.toml` in the source and
`share/podio/wordlist.toml` in the package. It has three keys:

| Key         | Contents                                                              |
| ----------- | --------------------------------------------------------------------- |
| `terms`     | Words and phrases. podio puts the tone on the full word or phrase.    |
| `stems`     | Parts of words. podio puts the tone only on the letters of the stem.  |
| `allowlist` | Words that podio must not censor.                                     |

```toml
allowlist = ["class", "cockpit", "shitake"]
stems = ["fuck", "shit"]
terms = ["cunt", "asshole", "assholes", "son of a bitch"]
```

podio ignores the case and the punctuation.

A term finds a full word or a full phrase. It does not find a part of a word,
thus the words "class", "assassin", and "cockpit" are safe. Each form of a
word is a different term. The term `asshole` does not find "assholes", thus
the list has the two terms.

A stem finds its letters in all the words that contain them. The tone goes
only on those letters:

| The speaker says | You hear             |
| ---------------- | -------------------- |
| "shitbird"       | tone, "bird"         |
| "bullshit"       | "bull", tone         |
| "motherfucking"  | "mother", tone, "ing" |

A stem finds all the forms of a word, thus it is not necessary to list them.
But a stem also finds the words that you want to keep. The stem `cock` finds
"cockpit" and "peacock". Use a stem only if no such word is possible, or put
each such word in the `allowlist`. If you are not sure, use terms.

podio applies these rules in this sequence:

1. A word in the `allowlist` is never censored.
2. A phrase has priority over a stem.
3. A stem has priority over a term. If the word list has the stem `shit` and
   the term `shitbird`, the tone goes only on "shit".

WhisperX gives the time of each letter, and podio uses these times to find
the stem in the audio. If WhisperX has no time for the letters of a word,
podio puts the tone on the full word.

To use a different list, give the file in `audio.toml`, or use the `--wordlist`
option. A word list has only the keys `terms`, `stems`, and `allowlist`. The
key `terms` is necessary, but it can be empty. podio gives an error message
for a different key, for a term or a stem that has no letters, and for a stem
that has more than one word.

### The tone

The tone is at −19 dBFS RMS. This value is 3 dB less than the delivery
loudness, thus the peaks of the tone are at −16 dBFS. You cannot change the
level in the configuration.

At each end of a span, the speech decreases and the tone increases during
5 ms. Thus the tone does not start or stop with a click.

To change the frequency of the tone, use the `--freq` option of
`podio censor` or `podio debug bleep`. The default is 1000 Hz.

## 8. Correct a problem in the sound

First, examine the noise floor of each take. This command measures the takes
and shows the chain. It writes nothing:

```sh
podio debug clean foz.mp4 josh.mp4 --dry-run
```

A value of −75 dB or lower is a quiet room. A higher value shows that a machine
was in operation.

Make these changes in `audio.toml`, not in the rig. To hear the result without
the transcription, use `podio debug clean foz.mp4`. It writes
`foz_cleaned.wav`.

`podio tune` makes these changes for you. It measures the take, and you
compare two versions by ear. Refer to section 9. The table below is for
changes that you make manually.

| Problem                                        | Change                                                                                      |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Constant hum, fan, air conditioner, or traffic | `[takes.X.afftdn] enabled = true`. If the noise stays, increase `reduction_db`.             |
| Room noise between the phrases                 | `[takes.X.gate] enabled = true`                                                             |
| The gate removes laughter or quiet words       | Decrease the offset: `threshold_db = "floor+8"`. Or increase `release_ms` to more than 250. |
| Noise that `afftdn` cannot remove              | `[takes.X.rnnoise] enabled = true`. Listen for damage to the laughter.                      |
| Too much low frequency                         | `[takes.X.highpass] f = 100`                                                                |
| The voice is dull                              | Use the `eq` stage. Refer to section 6.                                                     |
| Sharp "s" sounds                               | `[takes.X.deesser] intensity = 0.6`                                                         |
| The level goes from loud to quiet              | `[takes.X.compressor] ratio = 4`                                                            |
| You hear the clap before the clapper closes    | `[takes.X] audio_delay_frames = N`, where N is the number of frames between them.           |
| You hear the clap after the clapper closes     | `[takes.X] audio_delay_frames = -N`                                                         |

If a take is very different from usual, for example a different room or a
different microphone, change `audio.toml`. Do not change the rig.

## 9. Set the chain of a take with podio tune

`podio tune` sets the chain of one take and writes the settings to
`audio.toml`. Use it for a new speaker who has no rig, or for a take that
does not sound correct. There are three procedures:

| Procedure          | Command                        | Use it when                             |
| ------------------ | ------------------------------ | --------------------------------------- |
| Measurement only   | `podio tune FILE --auto`       | Nobody can listen.                      |
| Measurement and ear | `podio tune FILE`             | You are at the machine with headphones. |
| Through an agent   | `podio tune FILE STEP [VALUE]` | An AI agent does the steps for you.     |

podio writes nothing to `audio.toml` until you accept the result. When it
writes, it changes only the tables of that take. All the other lines stay the
same, and the old file stays as `audio.toml.bak`.

### What podio measures

podio measures the take before it applies a stage:

- the noise floor, and the level of the room in the pauses
- the level of the speech, and the level of the quietest speech
- the true peak
- the tone of the voice in six frequency bands
- the level of the sharpest "s"
- the difference between the loud phrases and the quiet phrases

It compares the tone, the "s" and that difference with two reference voices.
The reference voices are the two authors, each on a dynamic microphone that
is near the mouth. A different type of microphone can give different values
and be correct. Thus the measurement is only the start, and your ear makes
the decision.

### Measurement only

```sh
podio tune alex.wav --auto
```

podio measures the take, makes a chain from the measurements, and writes it.
It shows one line for each change, with the measurement that caused it:

```
alex   gate enabled off -> on: the softest speech (-50.1 dB) is 17.9 dB over the noise floor (-68.0 dB)
alex   gate threshold_db floor+12 -> floor+15: 2 dB under the softest speech, in whole dB
alex   gate range_db -40 -> -15: the room is turned down, not cut off
```

These are the rules:

| Stage        | Rule                                                                                   |
| ------------ | -------------------------------------------------------------------------------------- |
| `highpass`   | 80 Hz. 100 Hz if the voice has too much boom.                                          |
| `afftdn`     | On if the speech is less than 40 dB above the room. More reduction for a louder room.  |
| `gate`       | On if the quietest speech is 12 dB or more above the noise floor. The threshold is 2 dB below the quietest speech. The gate decreases the room by 15 dB. |
| `eq`         | A band that is more than 3 dB from the reference voices gets the opposite gain, 6 dB at most. |
| `compressor` | The threshold is 3 dB above the level of the speech. The ratio is higher for an irregular voice. |
| `deesser`    | More intensity for a sharper "s", less for a softer "s".                               |

podio does not change `rnnoise`. If the take is clipped, podio gives a
warning. No stage can repair a clipped take.

podio does not change a stage that you set in the rig. Thus a rig that you set
by ear stays correct for the subsequent episodes. If the take has settings of
its own in `audio.toml`, `--auto` stops and gives an error message. To measure
all the stages again and replace these settings, add `--force`. The old file
stays as `audio.toml.bak`.

When podio sets `afftdn` to on, it also sets `track_noise = false` and
`noise_floor_db = "floor+10"`. With the default values of the stage, `afftdn`
removes only a small part of the noise.

### Measurement and ear

```sh
podio tune alex.wav
```

1. podio measures the take and shows the measurements.
2. podio asks what you hear. Type one word or more from the list, with commas
   between them. Then push Enter.
3. If the take has no settings of its own in `audio.toml`, podio starts from
   the chain that the measurements give. It shows each change. If the take
   has settings, podio starts from those settings.
4. podio shows the first lever for the words that you typed. Push Enter.
5. podio plays one part of the take two times. The two versions are the same
   but for one lever. They have the same loudness. podio does not tell you
   which version has which value.
6. Type `1` if the first version is better, or `2` if the second version is
   better. Type `s` if you cannot hear a difference. Then push Enter.
7. Do steps 5 and 6 again. After three comparisons at most, podio has a value
   for the lever. Then it plays that value and the old value. If you prefer
   the old value, the lever keeps it.
8. podio goes to the next lever. After 12 answers, podio does not suggest a
   lever, because the ear becomes tired.
9. At the end, podio shows all the changes. Type `a` to accept. podio then
   writes `audio.toml`.

These are the keys. Push Enter after each key.

| Key   | Function                                                       |
| ----- | -------------------------------------------------------------- |
| `1`   | The first version is better.                                   |
| `2`   | The second version is better.                                  |
| `s`   | You cannot hear a difference. podio keeps the weaker value.    |
| `r`   | Play the two versions again.                                   |
| `u`   | Go back one step.                                              |
| `l`   | Go to a different lever. podio asks for its name.              |
| `f`   | Finish. podio shows the changes and asks if you accept them.   |
| `q`   | Stop. The work stays, and the same command continues it later. |
| `a`   | At the end: accept the changes and write `audio.toml`.         |
| `d`   | At the end: discard the changes.                               |

These are the words for what you hear:

| Word           | What you hear                                  | Levers                          |
| -------------- | ---------------------------------------------- | ------------------------------- |
| `muddy`        | Thick, and the words are not clear.            | `mud`, `box`                    |
| `boxy`         | As if the speaker is in a cardboard box.       | `box`                           |
| `nasal`        | As if the speaker speaks through the nose.     | `nasal`                         |
| `dull`         | Far away, as if below a blanket.               | `presence`, `air`               |
| `hissy`        | A constant hiss behind the voice.              | `denoise`, `air`                |
| `harsh_s`      | Each "s" is sharp.                             | `deess`                         |
| `boomy`        | Too much bass.                                 | `lowcut`, `boom`                |
| `uneven`       | Some phrases are much louder than others.      | `compression`                   |
| `choppy`       | Words, or the ends of words, are cut off.      | `gate_threshold`, `gate_depth`  |
| `noisy_pauses` | You hear the room between the words.           | `gate_depth`, `gate_threshold`  |
| `echoey`       | You hear the room around the voice.            | none: no stage removes an echo  |
| `nothing`      | You have no word for a problem.                | those that the measurements give |

These are the levers. Each lever is one setting of one stage. Most levers do
nothing at the first value of the range: the stage, or the band of the `eq`
stage, is then off. The levers `lowcut` and `gate_threshold` do not set
their stage to off. The lever `air` does nothing at 0 dB.

| Lever            | Setting                              | Range          | If the value is too high                   |
| ---------------- | ------------------------------------ | -------------- | ------------------------------------------ |
| `gate_depth`     | `gate`, `range_db`                   | 0 to −30 dB    | The room comes and goes with the voice.    |
| `gate_threshold` | `gate`, `threshold_db`               | `floor+6` to `floor+30` | Quiet words and the ends of words are cut off. |
| `denoise`        | `afftdn`, `reduction_db`             | 0 to 24 dB     | The voice sounds as if it is in water.     |
| `lowcut`         | `highpass`, `f`                      | 60 to 140 Hz   | The voice is thin.                         |
| `boom`           | `eq`, the band at 110 Hz             | 0 to −8 dB     | The voice is small.                        |
| `mud`            | `eq`, the band at 280 Hz             | 0 to −8 dB     | The voice is hollow.                       |
| `box`            | `eq`, the band at 560 Hz             | 0 to −8 dB     | The voice is far away.                     |
| `nasal`          | `eq`, the band at 1200 Hz            | 0 to −8 dB     | The vowels are not clear.                  |
| `presence`       | `eq`, the band at 3300 Hz            | 0 to +6 dB     | The voice is hard and makes the ear tired. |
| `air`            | `eq`, the band at 11000 Hz           | −8 to +4 dB    | Up: hiss and a sharp "s". Down: a dull voice. |
| `compression`    | `compressor`, `ratio`                | 1 to 6         | The voice is flat, and the room becomes loud between the words. |
| `deess`          | `deesser`, `intensity`               | 0 to 1         | An "s" becomes a lisp.                     |

The lever `gate_threshold` does nothing while the gate is off. Set
`gate_depth` first.

One search goes through half of the range of a lever, on each side of the
value that the lever has. If you want a value that is farther away, set the
same lever again.

podio keeps the work in the directory `.podio/tune/NAME`, adjacent to the
take. The file `candidate.toml` in that directory shows the lines that podio
writes when you accept. podio removes the directory when you accept or
discard. If you change the take, its `audio.toml` or its rig during the
work, podio stops with a message. Then discard the work and start again.

podio plays the sound with `ffplay`, which comes with ffmpeg. If you add
`--no-play`, podio plays nothing. It writes the two versions as `first.wav`
and `second.wav` in the directory of the work, and you can play them with a
different program.

### Through an agent

An AI agent can do the same procedure for you. It sends one step with each
command, and podio prints one JSON object for each step:

```sh
podio tune josh.wav start muddy,uneven
podio tune josh.wav lever mud
podio tune josh.wav play
podio tune josh.wav answer first
podio tune josh.wav undo
podio tune josh.wav accept
```

| Step                           | Function                                          |
| ------------------------------ | ------------------------------------------------- |
| `start [WORDS]`                | Measure the take and start the work.              |
| `status`                       | Show the condition of the work.                   |
| `lever NAME`                   | Start to set one lever.                           |
| `play`                         | Play the two versions.                            |
| `answer first\|second\|same`   | Give the answer to a comparison.                  |
| `undo`                         | Go back one step.                                 |
| `accept`                       | Write the changes to `audio.toml`.                |
| `discard`                      | Remove the work and write nothing.                |

To give the agent its instructions, use this command and give the output to
the agent:

```sh
podio tune --guide
```

The steps and the keys use the same work. Thus you can start with the keys
and continue with the steps, or the opposite.

### Save the result as a rig

If the take is typical for the speaker, save the chain as a rig. Then the
subsequent episodes use it:

```sh
podio tune alex.wav --auto --save-rig alex
podio tune alex.wav --save-rig alex          # with the keys
podio tune alex.wav accept --save-rig alex   # as a step
```

podio writes the rig `alex.toml` into the directory of your rigs. Refer to
section 5. If you use `--rigs`, podio writes it into that directory. podio
does not write over a rig that is there, unless you add `--force`.

### After the change

To hear the full take through the new chain, use this command. It writes
`alex_cleaned.wav`:

```sh
podio debug clean alex.wav
```

## 10. Record a bumper

```sh
podio devices                        # shows the microphones
podio bumper                         # writes bumper.wav
podio bumper outro.wav --device 2    # uses a number from podio devices
```

Push `q` to stop the recording.

podio records one channel at 48 kHz and writes 24-bit audio. The chain does
not operate on a bumper, and its loudness is as recorded. To set it to the
loudness of the takes, use this command:

```sh
podio prep intro.wav --rig josh --no-bleep   # writes intro_prepped.wav
```

Without `--rig`, a rig with the name of the file is necessary, or an
`audio.toml` that gives one.

The numbers of `podio devices` are positions in that list. The numbers change
when you connect a device. A name is more stable:

```sh
podio bumper --device "RØDE PodMic USB"
```

`podio bumper` does not write over its output file. To record over a file, use
the `--force` option. If ffmpeg stops with an error,
podio gives an error message and the file is not a complete recording.

### Find the speech in a bumper

A recording has room before the first word and after the last word: a
breath, the click of a key. `podio speech` finds where the speech starts and
where it ends.

```sh
podio speech intro.wav
```

```json
{
  "version": 1,
  "file": "intro.wav",
  "speech": {
    "start": 0.69,
    "end": 7.57
  }
}
```

The times are in seconds from the start of the file. The end time is never
after the end of the file. If podio finds no speech, `"speech"` is `null`.
podio does not write a file and does not change the recording. Use the times
as the In point and the Out point in the video editor.

podio uses no model for this function. The same file always gives the same
times. podio measures the level of each 10 ms of the file, and then does
these steps:

1. It finds the voice. Between 100 Hz and 1 kHz a voice is strong, and a
   breath and a click are weak. The first and the last sound that is strong
   there, for 50 ms or more, are the limits of the voice.
2. It adds the consonants. An "s" before the first vowel and a "t" after
   the last vowel are weak between 100 Hz and 1 kHz. But they are as loud as
   speech in the full band, and they are not more than 120 ms from the
   voice. A breath is not as loud as that.
3. It follows the sound while the sound continues without an interruption.
   This keeps the end of the last sound, and a soft consonant such as an "f".
4. It adds a handle of 100 ms before the start and after the end.

The function is for one line from one speaker. A breath that touches a
word stays in the bounds. If a file has a constant noise and no speech,
podio gives the full file as the speech. If a file has only a breath and no
speech, podio gives the breath as the speech.

## 11. Master the edit

Do these steps when the edit in the video editor is complete.

1. Export the edit from the video editor as a `.mov` file. Use H.264 for the
   picture and PCM for the audio (`pcm_s24le`, 48 kHz).
2. Use this command:

   ```sh
   podio master episode.mov
   ```

podio does these steps on the export:

1. It measures the loudness of the mix and sets it to −16 LUFS with one gain.
2. It applies one compressor to the mix: 2:1 above −18 dB. This decreases the
   difference between a loud speaker and a quiet speaker.
3. It sets the audio to the delivery loudness: −16 LUFS, peaks below −1 dBTP.
4. It copies the picture and encodes the audio as 192 kbps AAC.
5. It measures the encoded file and shows the result.

podio writes `episode_mastered.mp4`. This is the file to publish.

podio copies the picture and does not encode it again. Thus the picture codec
of the export must be a codec that an `.mp4` file can contain. The master has
all the frames of the export.

An export with AAC audio is also permitted, for example an `.mp4` file. But
then the audio is encoded two times.

If the encoded file is more than 1 LU from −16 LUFS, or if a peak is above
−1 dBTP, podio shows a `WARN` line. The file is written.

| Option          | Function                                              |
| --------------- | ----------------------------------------------------- |
| `--no-compress` | Do not apply the compressor. Do the other steps.      |
| `--out`         | The output file. The default is `FILE_mastered.mp4`.  |

During the operation, podio writes two temporary audio files. For an episode
of one hour with two channels, their total size is approximately 2.4 GB.

## 12. Command reference

| Command                 | Function                                                            |
| ----------------------- | ------------------------------------------------------------------- |
| `podio prep FILE...`    | Makes each file ready for the video editor.                         |
| `podio master FILE`     | Masters the export of the video editor. Writes `FILE_mastered.mp4`. |
| `podio censor FILE`     | Puts the tones on one file and does nothing more.                   |
| `podio init [FILE...]`  | Writes an `audio.toml` with all the settings as comments.           |
| `podio tune FILE`       | Sets the chain of one take by measurement and by ear. Writes `audio.toml`. |
| `podio devices`         | Shows the microphones of this machine.                              |
| `podio bumper [OUT]`    | Records a bumper.                                                   |
| `podio speech FILE`     | Shows where the speech of one file starts and ends, as JSON.        |
| `podio debug clean`     | Applies the chain and the loudness only. Writes `NAME_cleaned.wav`. |
| `podio debug detect`    | Makes a manifest and a transcript from one file.                    |
| `podio debug bleep`     | Puts the tones on one file from one manifest.                       |
| `podio debug mux`       | Puts an audio file on a video file.                                 |
| `podio debug normalize` | Decodes a file to 16 kHz, one channel.                              |

### Options of prep

| Option             | Default           | Function                                                    |
| ------------------ | ----------------- | ----------------------------------------------------------- |
| `--no-bleep`       | off               | Do not transcribe and do not put tones on the audio.        |
| `-j`, `--jobs`     | all the files     | The number of files at the same time: 1 or more. They divide the processor. |
| `--keep-temp`      | none              | Keep the intermediate files in this directory.              |
| `--wordlist`       | the included list | A different word list for all the files.                    |
| `--rigs`           | your rigs, then the included rigs | The only directory to read rig files from. Refer to section 5. Also in `debug clean`. |
| `--rig`            | the name of the file | The rig for all the files. Also in `debug clean`.        |
| `--rnnoise-models` | `$RNNOISE_MODELS` | The directory of the `.rnnn` files. Also in `debug clean`.  |

`podio prep` also has the options of the detection. Refer to the next table.

### Options of the detection: prep, censor and debug detect

| Option             | Default           | Function                                                    |
| ------------------ | ----------------- | ----------------------------------------------------------- |
| `--out`            | `manifest.json`   | `debug detect` only: the manifest file. The transcript gets a related name. |
| `--wordlist`       | the included list | A different word list. For `prep`, refer to the table above. |
| `--inset`          | `0.03`            | Decrease each span by this quantity of seconds at each end. |
| `--min-confidence` | `0.0`             | Remove the detections below this value.                     |
| `--model`          | `base.en`         | The WhisperX model. `large-v3` is more accurate but slower. |
| `--asr-device`     | `cpu`             | The processor for WhisperX: `cpu` or `cuda`.                |
| `--language`       | `en`              | The language of the speech.                                 |

The `--inset` option keeps the first sound and the last sound of the word
audible. It does not move the end of a span that is in the middle of a word,
because then a part of the stem would be audible. A span that becomes empty
is removed. Two spans that touch become one span.

### Other options

| Command           | Option      | Default               | Function                                   |
| ----------------- | ----------- | --------------------- | ------------------------------------------ |
| `master`          | `--no-compress` | off               | Do not apply the compressor.               |
| `master`          | `--out`     | `FILE_mastered.mp4`   | The output file.                           |
| `censor`          | `--out`     | `FILE_censored.mov` or `FILE_censored.wav` | The output file.      |
| `censor`          | `--freq`    | `1000`                | The frequency of the tone in Hz.           |
| `debug clean`     | `--dry-run` | off                   | Measure and show the chain. Write nothing. |
| `debug bleep`     | `--out`     | `censored.wav`        | The output file.                           |
| `debug bleep`     | `--freq`    | `1000`                | The frequency of the tone in Hz.           |
| `debug mux`       | `--out`     | `VIDEO_muxed.mov`     | The output file.                           |
| `debug mux`       | `--audio-delay-frames` | `0`        | Move the audio by this number of frames.   |
| `debug normalize` | `--out`     | `normalized.wav`      | The output file.                           |
| `bumper`          | `--device`  | the system microphone | A number or a name.                        |
| `bumper`          | `--force`   | off                   | Record over the file if it is there.       |
| `init`            | `--force`   | off                   | Write over the `audio.toml` if it is there. |
| `tune`            | `--auto`    | off                   | Set the chain from the measurements only.  |
| `tune`            | `--no-play` | off                   | Write each comparison as files and play nothing. |
| `tune`            | `--save-rig` | none                 | Also write the chain as a rig with this name. |
| `tune`            | `--force`   | off                   | With `--auto`: replace the settings of the take. With `--save-rig`: write over the rig if it is there. |
| `tune`            | `--guide`   | off                   | Show the instructions for an agent and stop. |
| `tune`            | `--rigs`, `--rig`, `--rnnoise-models` | as for `prep` | Refer to the options of prep. |
| `init`            | `--rigs`    | your rigs, then the included rigs | The only directory to read rig files from. |
| all               | `--version` | —                     | Show the version and stop.                 |
