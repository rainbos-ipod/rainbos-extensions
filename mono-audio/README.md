# Mono Audio

Plays both channels mixed to the same signal in each ear, for a person with hearing in one ear or who shares one
earbud. Turned on and off in Settings, after Sound Check. It builds on the audio path
findings of [ticket 0048](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/audio-path-and-eq.md).

## The design

For each frame, with Mono Audio on:

```text
left = right = (left + right) / 2, rounded down
```

The mean of two 16-bit samples is in range, so nothing clips and nothing clamps. A sound in one channel plays in
both at half its amplitude, 6 dB down; a centred sound plays as it was. The loop, `mono_run` in `mono_audio.c`, is
10 ARM instructions a frame: the left half sign-extended plus the right half shifted down, then the sum shifted into
the high half with its half bit cleared, and copied into the low half.

## Where it runs

A stage in the core's audio chain, `add_audio` at `RAINBOS_AUDIO_MONO` (API 1.6; see the core's
[Audio stages](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md#audio-stages)), which runs at `0x115c1c` in the output worker's DSP chain
`0x115b68` on the CPU, after Apple's EQ, on every MP3, AAC and WAV slot. Mono Audio comes before Crossfeed and, when
on, ends the chain: Crossfeed on one signal in both ears would only blur it, and costs 35 instructions a frame for
that. Crossfeed sees the slot pass with no frames and starts afresh once Mono Audio goes off. With Mono Audio off the
stage returns before reading the slot, so the output is stock's sample for sample.

On the iPod Video (5G and 5.5G, RetailOS 1.3) the RainbOS Video core runs the same chain at `0x24ac78`, in the decoder
step `0x24ab48`, after Apple's EQ and the format step; the item goes after Sound Check there too.

## The setting

Settings > Mono Audio, after Sound Check (after Crossfeed when Crossfeed loaded first), shows Apple's Off or On in
the chosen language and flips on Select, through the core's API 1.2. The value is kept in `RainbOS\mono.set`: the
magic `RMO1`, the value and its complement; a missing or foreign file reads as Off. As the core does, it writes
nothing on FireWire or USB power. At boot it logs `mono-audio: Mono Audio after Sound Check, On` or `Off` to
`RainbOS/load.txt`.

## What it costs

Measured by the test with ticket 0048's audio-probe on a 12 s stereo tone, 5 s from 2 s in: 0.44 M CPU
instructions a second, 10.0 a frame, about 0.55% of the CPU at 80 MHz. The COP is unchanged. It takes no fast RAM:
the 44-byte loop and its 4 bytes of state stay in the extension's heap block in SDRAM, and the CPU's cache holds the
loop while it runs.

## Test

```sh
python3 mono-audio/test_mono_audio.py
```

It checks that a left-only tone plays at half amplitude in both channels, sample for sample against Mono Audio's
arithmetic; that with Mono Audio off, and with no extension, the output is stock's; that the setting shows, changes
and survives a restart; that Mono Audio and Crossfeed load together, with both on giving Mono Audio's output and with
Crossfeed alone on Crossfeed's; and the cost, when the probe is built.

## On the 3G

The same source builds for the iPod 3G against rainbos-3g's `sdk/` (ticket 0250). 2.3 runs its DSP chain, and so
the core's audio stages, on the COP rather than the CPU; the stage sees the same 16-bit stereo slots after Apple's
EQ. Its Settings row comes after Sound Check, as on the 4G, and the setting file is not written on FireWire power,
GPIO C4 low on the PP5002, through `RAINBOS_EXTERNAL_POWER()` in the 3G's `rainbos.h`. In rainbow-emu it costs
9.8 COP instructions a frame, 0.43 M a second, 1.8% of the 24 MHz 2.3 runs at while a song plays; rainbos-3g's `docs/research/3g-audio-path.md` has the measurements. The 3G suite:

    python3 mono-audio/test_mono_audio_3g.py

## On the mini 2G

The same source builds for the mini 2G's 1.4.1 against rainbos-mini's `sdk/`, as Crossfeed does, with no new names.

```sh
RAINBOS_MODEL=ipod-mini-2g python3 mono-audio/test_mono_audio.py
```

runs the suite on rainbow-emu's mini 2G, as Crossfeed's README describes; the cost part is skipped there.

## On the Video

The same source builds for the iPod Video 5G and 5.5G against rainbos-video's `sdk/` (ticket 0243), where the stage
runs as described under Where it runs. Its Settings row comes after Sound Check, and the setting file is not written
on external power, GPIO L3 low or L4 high, through `RAINBOS_EXTERNAL_POWER()` in the Video's `rainbos.h`. The Video
suite runs on the model `RAINBOS_MODEL` names, with the same checks but the instruction count, which needs the 4G
mono's audio-probe; `videotest.py` says what it needs:

    RAINBOS_MODEL=ipod-video-5g python3 mono-audio/test_mono_audio_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 mono-audio/test_mono_audio_video.py
