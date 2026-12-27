# tune sets one lever at a time by ear, from a measured start, and an agent drives the same session

`podio tune` sets the chain of a take. It does not search for the best chain, and it
does not ask a person for numbers. It measures the take, makes a first chain from the
measurements, and then asks which of two versions sounds better, with one lever
different between them.

**The start is measured.** The profile of the raw take gives the settings that a
measurement can decide: a gate threshold between the room and the softest speech, a
denoiser by how far the speech is over the room, a compressor threshold by the level
of the speech, an equalizer band where the tone is more than 3 dB from the reference
voices. The rules are crude on purpose, and each prints its reason. A measurement
cannot hear. The reference voices are two speakers on two close dynamic microphones,
so a different microphone can measure far from them and sound right. So the measured
chain is where the ear starts, not the result. A take that already has settings of its
own starts from those, because they can be the result of an earlier session by ear.

**One lever at a time.** A chain has more than twenty settings. A person cannot say which
of two chains is better when they differ in five of them, and cannot say why. With one
difference the answer means one thing. The levers are a table of twelve: each is the
one setting of a stage, or the one band of the equalizer, that an ear can judge. A
person says what they hear in plain words (`muddy`, `uneven`), and a second table
gives the levers for each word.

**By halving, not by a slider.** A person who cannot name a value can still tell two
values apart when they are far apart. The search compares the points at a quarter and
three quarters of the range and keeps the half of the better one. Three comparisons
bring a lever to an eighth of where the search started, and no lever is set finer than
that. "No difference" keeps the gentler half, so a change that nobody
hears is not made. A last comparison sets the value found against the value before,
because three answers can lead away from a setting that was right.

**The two versions have the same loudness and a hidden order.** The louder of two
versions sounds better, whatever was done to it. So each version gets one constant
gain to the same loudness, with no limiter, which would be a second difference. The
order is random, and neither the screen nor the JSON gives it before the answer: a
listener who knows which is the stronger setting hears what they expect.

**Twelve answers.** After twelve comparisons the session suggests no more levers. The
reason is a tired ear. The number is a decision, not a measurement: it is three levers
at four comparisons each.

**An agent drives the same session.** The session is a list of events: what was
heard, each lever picked, each answer. The chain so far and the next comparison are
calculated from the list each time. So each step can be one command that reads the
list, adds one event and prints one JSON object. The keys of the terminal and the
steps of an agent call the same functions, and a session started by one can be
continued by the other. The alternatives were a long-running process that an agent
talks to, which leaves state in a process that can die, or a separate code path for
agents, which then differs from the one a person tests by hand. `podio tune --guide`
prints the instructions for the agent from the same tables, so they cannot describe a
lever that is not there.

## Consequences

Undo drops the last event. There is no other bookkeeping, and no state that can
disagree with the list. The price is that each step renders its comparison again:
about 0.4 s for a step on a take of 72 minutes, because only the excerpt is decoded.

The order of a comparison comes from a seed in the session file. Anyone who reads the
file and runs the same calculation can know the order. This keeps an honest listener
blind; it does not stop one who wants to cheat.

One search covers half the range of a lever on each side of its value. A value farther
away takes a second search of the same lever.

Levers are set one after the other, so the result can depend on their order: the mud
that was removed first changes how much presence the voice then needs. A session does
not go back over a lever by itself. The person can pick it again.

`--auto` uses the measured start as the result. It is for a take that nobody can
listen to, and it can be wrong in every way that the reference voices are not that
voice. So it does not undo what was set by ear: it refuses a take with settings of its
own, and it keeps each stage that the rig sets differently from the rig `default`. Only
`--force` measures those again. A rig with a stage switched off by ear, where `default`
has it off too, cannot be told from one that nobody has set.

Nothing is written to `audio.toml` before the session is accepted. Then only the
tables of that take are replaced, the other bytes of the file stay, and the old file
is kept as `audio.toml.bak`. Comments inside the tables of that take are lost.
