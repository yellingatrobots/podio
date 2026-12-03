# podio levels each take, masters the NLE's export, and keeps PCM between them

Replaces 0001, 0003 and 0005, which are deleted. 0001 kept delivery loudness out of
podio, 0003 set it on the NLE's mixdown only, and 0005 set it on each take only. It is
now set in both places, and this record carries what still holds of the three.

**Each take leaves `podio prep` at delivery loudness:** -16 LUFS integrated, under
-1 dBTP. The objection to this was that two takes at -16 sum louder than -16. That
holds only where the speakers overlap. Integrated loudness is gated, so each take is
measured while its speaker talks, and where speakers alternate the mix sits at about
the level of each take. This show has little crosstalk, so the edit is done on takes
that are already at the level of the episode.

**`podio master` runs on the NLE's export** and writes `NAME_mastered.mp4`. The mix
does not stay at the level of its takes: overlapping speakers, bumpers, music and any
fader moved in the NLE shift it, and nothing else checks the file that is published.
Mastering is three steps. One constant gain brings the mix to -16 LUFS. One bus
compressor (2:1 above -18 dB, 20 ms attack, 250 ms release) evens out what the
compressors of the rigs cannot see, one speaker against the other. Then the
gain-and-limiter loop of `deliver.level` sets -16 LUFS under -1 dBTP, as it does for a
take. The gain is before the compressor so that the threshold has the same effect at
any export level. `loudnorm` is not used in either place, for 0002's reasons.

**The audio is PCM from prep to master.** A prepped video is a `.mov` with 24-bit PCM
audio, whatever container the source was, and the NLE should export PCM. The reason is
to count lossy encodes: with AAC from prep, the audio was encoded by prep, by the NLE
and by the publisher, and a master after the NLE would have added a fourth. With PCM
on both sides of the NLE, the AAC that `podio master` writes is the only encode before
upload. PCM costs 518 MB for each channel-hour (24-bit, 48 kHz), which is small beside
the picture. The picture is copied by prep and by master, so the NLE's export is its
only re-encode.

`prep` takes one source file and gives back one file: a `.mov` with the picture
copied, or a 24-bit 48 kHz wav for a wav. A wav with the same name beside a video is
used as its audio. All the intermediates live in a temporary directory. The steps stay
available on their own under `podio debug`.

Denoise, gate, EQ and de-ess stay in the rigs. They need one speaker and one noise
floor, and the mix has neither.

## Consequences

Crosstalk, laughter over speech and other overlaps play louder than -16 LUFS in the
NLE. The master is what brings the mix back, so the takes are not lowered to make room.
Each take is limited once in prep and the mix once in master. Where the mix arrives
near -16 LUFS the second limiter does little.

The NLE must export a picture codec that an mp4 carries (H.264), because master copies
it, and should export PCM audio; an AAC export still masters, with one more encode.
The bus compressor is fixed, with `--no-compress` to remove it; if it needs settings,
they belong in `audio.toml` as a master chain.

Neither prep nor master fails when the file it wrote misses the target by more than
1 LU or goes above -1 dBTP. It reports it. The working files of a one-hour stereo
episode are about 2.4 GB in the temporary directory.

The tone follows the target: -19 dBFS RMS, 3 dB under delivery loudness, so its peak
sits at -16 dBFS. There is no review loop for a manifest inside prep. A manifest can
be edited by hand and rendered with `podio debug bleep`, then put over the picture
with `podio debug mux`.
