# podio masters the NLE's export, and prep writes PCM

Partly supersedes 0005, which said nothing runs after the NLE and that prep writes
an mp4 with AAC audio. Takes still leave prep at -16 LUFS integrated, under -1 dBTP.
Two things change: a prepped video is a `.mov` with 24-bit PCM audio, and
`podio master` runs on the NLE's export and writes `NAME_mastered.mp4`.

The container changed to count lossy encodes. With AAC from prep, the audio was
encoded by prep, by the NLE and by the publisher. A master after the NLE would
have added a fourth. With PCM in a `.mov` from prep, and PCM exported from the NLE,
the AAC that `podio master` writes is the only encode before upload. PCM costs
518 MB for each channel-hour (24-bit, 48 kHz), which is small beside the picture.
The picture is copied by prep and by master, so the NLE's export is its only
re-encode.

The master came back because 0005's consequence came true in a wider form: the mix
does not stay at the level of its takes. Overlapping speakers, bumpers, music and
any fader moved in the NLE shift it, and nothing checked the file that is
published. Mastering is three steps. One constant gain brings the mix to -16 LUFS.
One bus compressor (2:1 above -18 dB, 20 ms attack, 250 ms release) evens out what
the compressors of the rigs cannot see, one speaker against the other. Then the
gain-and-limiter loop of `deliver.level` sets -16 LUFS under -1 dBTP, as it does
for a take. The gain is before the compressor so that the threshold has the same
effect at any export level. `loudnorm` is still not used, for 0002's reasons.

Denoise, gate, EQ and de-ess stay in the rigs. They need one speaker and one noise
floor, and the mix has neither.

## Consequences

`NAME_prepped.mov` replaces `NAME_prepped.mp4`: a project that points at the old
files must be pointed at the new ones. The NLE must export a picture codec that an
mp4 carries (H.264), because master copies it, and should export PCM audio; an AAC
export still masters, with one more encode. Each take is limited once in prep and
the mix once in master. Where the mix arrives near -16 LUFS the second limiter does
little. The bus compressor is fixed, with `--no-compress` to remove it; if it needs
settings, they belong in `audio.toml` as a master chain. Master does not fail when
the encoded file misses the target by more than 1 LU or goes above -1 dBTP. It
reports it. The working files of a one-hour stereo episode are about 2.4 GB in the
temporary directory.
