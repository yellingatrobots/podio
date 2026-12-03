# One constant gain and a limiter instead of loudnorm

Audio is brought to delivery loudness by measuring its integrated loudness and
applying one constant `volume` gain, then a true-peak limiter. `loudnorm` is not used
at all, which will surprise anyone who has normalised audio with ffmpeg before.

Two reasons. First, `loudnorm` compresses loudness *range* as well as setting level,
and it does so invisibly. A take has already been through the compressor of its rig,
and the mix through the bus compressor, so the audio would be compressed twice, the
second time by something with no settings. A constant gain leaves dynamics to the
compressor stages, which have knobs you can see. Second, `loudnorm` silently abandons
`linear=true` and rides gain over time whenever the source loudness range exceeds the
target; measured on episode 16 it was already doing exactly that, so the "no pumping"
claim of the script podio replaced was false in practice.

## Consequences

Clip safety becomes ours to provide, since a constant gain has none. A limiter follows
the gain. `alimiter` limits sample peaks only, so it runs at four times the working
rate, where samples land close to the inter-sample peaks. Its ceiling is -1.5 dB, half
a dB under the -1 dBTP limit, for the overshoot AAC encoding adds.

Limiting costs integrated loudness: about two units on raw speech. So the audio is
rendered again with the shortfall added to the gain, until it lands within 0.2 LU, for
at most four passes, each a full render. A render that the passes run out on is kept
and reported, not failed. The gain, the limiter and the loop are `deliver.level`, which
prep runs on each take and master runs on the mix.
