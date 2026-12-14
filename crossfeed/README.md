# Crossfeed

Mixes some of each channel into the other for headphone listening, so a hard-panned sound no longer plays in one ear
only. Turned on and off in Settings, after Sound Check. It builds on the audio path findings
of [ticket 0048](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/audio-path-and-eq.md).

## The design

The cheap kind Rockbox and bs2b use: each ear gets its own channel and a quieter, low-passed, slightly delayed copy
of the other. For each frame:

```text
left  = DIRECT x left  + CROSS x lowpass(right, 13 frames ago)
right = DIRECT x right + CROSS x lowpass(left, 13 frames ago)
```

| Part | Value | Why |
|---|---|---|
| Delay | 13 frames, 0.29 ms at 44.1 kHz | about the time sound takes around the head |
| Low-pass | one pole at 700 Hz, `y += (1 - e^(-2 pi 700 / 44100)) (x - y)` | the head's shadow; bs2b's default cut-off |
| Cross level | 4.5 dB below the direct path at low frequencies | bs2b's default feed level |
| Gains | `DIRECT` = 1 / (1 + 10^(-4.5/20)) = 0.627 (-4.06 dB), `CROSS` = 1 - `DIRECT` = 0.373 (-8.56 dB) | they add up to one |

So a sound in the left channel only plays in the left at -4.06 dB and in the right 13 frames later at -8.56 dB below
700 Hz, falling off above it: -8.65 dB at 100 Hz and -18.9 dB at 2,205 Hz, relative to the input.

**No clipping.** The gains add up to one and the low-pass never overshoots its input, so every output sample is a
weighted mean of two samples in range: full scale in both channels, hard-panned, in antiphase or random, cannot
overflow, and nothing clamps. The price is level: a hard-panned sound plays 4.06 dB quieter, which the volume makes
up. A centred sound below the cut-off plays at its own level.

**Arithmetic.** Integer only, for the ARM7TDMI: gains in Q15, the low-pass step in Q16 and its state with 14
fractional bits, four `smull` and two `mla` a frame. Rounded to nearest at the end. The frame loop, `cf_run` in
`crossfeed.c`, is ARM assembly: 35 instructions a frame where clang's C took 44, with the constants and the state in
registers and a constant as each multiply's Rs, which the ARM7TDMI finishes in two multiplier steps. It computes
exactly what the C did.

## Where it runs

Crossfeed is a stage in the core's audio chain, `add_audio` at `RAINBOS_AUDIO_CROSSFEED` (API 1.6, ticket 0107;
see the core's [Audio stages](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md#audio-stages)), which runs at `0x115c1c` in the output worker's
DSP chain `0x115b68` on the CPU: the instruction after the call at `0x115c18`, where every MP3, AAC and WAV slot is
final 16-bit interleaved stereo at the output rate, after the EQ. Version 1.0 hooked that site itself. A slot is
1,152 frames (1,024 for AAC). It works on the slot in place and keeps its state, the last 13 frames and each
channel's low-pass, from slot to slot. Turning Crossfeed on clears the state, and so does a slot that passes it by
with no frames, because Mono Audio, earlier in the chain, is on and ended it. With Crossfeed off the stage returns
before reading the slot, so the output is stock's sample for sample.

On the iPod Video (5G and 5.5G, RetailOS 1.3) the RainbOS Video core runs the same chain at `0x24ac78`, in the decoder
step `0x24ab48`, after Apple's EQ and the format step; the item goes after Sound Check there too.

## The setting

Settings > Crossfeed, after Sound Check, shows Apple's Off or On in the chosen language and flips on Select,
through the core's API 1.2 (`add_setting`, `register_value`), as
[the settings findings](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/settings-items.md) describe. The value is kept
in `RainbOS\crossfeed.set`: the magic `RCF1`, the value and its complement. A missing or foreign file reads as Off.
As the core does, it writes nothing on FireWire or USB power; a change made there lasts until the player restarts.
At boot it logs `crossfeed: Crossfeed after Sound Check, On` or `Off` to `RainbOS/load.txt`.

## What it costs

Measured in rainbow-emu at 80 MHz, one instruction a cycle, 5 s from 2 s into ticket 0048's test music, with
`research/0085-crossfeed/measure.sh`, for the first version, whose loop was C:

| Playing | CPU, Crossfeed off | CPU, Crossfeed on | Added |
|---|---|---|---|
| MP3 320 kb/s | 6.54 M instructions/s, 8.2% | 8.47 M, 10.6% | 1.93 M/s, 2.4% |
| AAC 256 kb/s | 10.55 M, 13.2% | 12.47 M, 15.6% | 1.92 M/s, 2.4% |

About 44 instructions a frame. The assembly loop (ticket 0069's amendment of 2026-12-06) adds 1.54 M instructions a
second, 34.9 a frame, measured by the test on a 12 s stereo tone. By the ARM7TDMI's timings
(`research/0069-eq-speed/cycles.py`) the loop takes 61 cycles a frame, 2.69 M a second, where the C took 74, 3.26 M,
counting the code and the ring as cache hits and leaving out the wait on the slot's one uncached read and write a
frame, which both make. The COP is unchanged. The code and its 64 bytes of state stay in the extension's heap block
in SDRAM: fast RAM is small and shared, the loop is 140 bytes that the CPU's cache holds while it runs, and the core
offers extensions no fast RAM.

## Test

```sh
python3 crossfeed/test_crossfeed.py
```

Needs what `core/test_e2e.py` needs; the MP3 and AAC part also needs `ffmpeg`, `lame`, `afconvert` and ticket 0048's
probe built (`cd research/0048-audio-path/probe && cargo build --release`), and is skipped without them. It boots
eleven runs in rainbow-emu and two probe runs, about a minute and a half in all, and records the I2S output with `record`:

- Songs that are a sine in the left channel only (`testlib --tone <hz> --left-only`). With Crossfeed turned on, the
  right channel starts exactly 13 frames after the left, the left plays at -4.06 dB, and the right is
  `-4.5 dB + the one-pole's gain` below the left: at 100 Hz and at 2,205 Hz, each within 0.05 dB.
- The 100 Hz song with Crossfeed off and on Apple's firmware: the same sample for sample, bar the last 1,152 frames
  of each song, which stock loses and the core's WAV fix plays, and the right channel silent.
- Settings with Crossfeed Off and On: only the value on its row changes. A restart on the disk the first run left
  shows On again and plays with the crossfeed.
- The first song of the 100 Hz library and of a 1 kHz library in both channels, with Crossfeed on and off: what
  plays with it on is, sample for sample, the design's arithmetic, worked in Python, applied to what plays with it
  off.
- With ticket 0048's audio-probe: CPU instructions over 5 s of a 12 s stereo tone, Crossfeed on against off, add
  less than 36 a frame, and every frame plays. Skipped without the probe.
- MP3 at 320 kb/s and AAC at 256 kb/s with Crossfeed on and off: every 5 s window holds exactly 220,500 frames, so
  the output never ran dry, and the two differ.

## On the 3G

The same source builds for the iPod 3G against rainbos-3g's `sdk/` (ticket 0250). 2.3 runs its DSP chain, and so
the core's audio stages, on the COP rather than the CPU; the stage sees the same 16-bit stereo slots after Apple's
EQ. Its Settings row comes after Sound Check, as on the 4G, and the setting file is not written on FireWire power,
GPIO C4 low on the PP5002, through `RAINBOS_EXTERNAL_POWER()` in the 3G's `rainbos.h`. In rainbow-emu it costs
34.5 COP instructions a frame, 1.52 M a second, 6.3% of the 24 MHz 2.3 runs at while a song plays; rainbos-3g's `docs/research/3g-audio-path.md` has the measurements. The 3G suite:

    python3 crossfeed/test_crossfeed_3g.py

## On the mini 2G

The same source builds for the mini 2G's 1.4.1 against rainbos-mini's `sdk/`. It is a stage in the core's audio chain,
which rainbos-mini's core runs at 1.4.1's DSP output `0x10cb18`, and it names no Apple address of its own beyond the file
calls, so the port needed no new names.

```sh
RAINBOS_MODEL=ipod-mini-2g python3 crossfeed/test_crossfeed.py
```

runs the suite on rainbow-emu's mini 2G (`--model mini2g`), with the firmware area built by rainbos-mini's
`core/area.py`. Settings shows Crossfeed after Sound Check on the 138 by 110 screen as on the 4G mono, and every check
passes. The cost part is skipped: ticket 0048's probe runs the 4G mono only. On a mini core without the WAV fix
(ticket 0229), the comparison with stock expects whole songs of the same length.

## On the Video

The same source builds for the iPod Video 5G and 5.5G against rainbos-video's `sdk/` (ticket 0243), where the stage
runs as described under Where it runs. Its Settings row comes after Sound Check, and the setting file is not written
on external power, GPIO L3 low or L4 high, through `RAINBOS_EXTERNAL_POWER()` in the Video's `rainbos.h`. The Video
suite runs on the model `RAINBOS_MODEL` names, with the same checks but the instruction count and the MP3 and AAC runs, which need the 4G
mono's audio-probe; `videotest.py` says what it needs:

    RAINBOS_MODEL=ipod-video-5g python3 crossfeed/test_crossfeed_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 crossfeed/test_crossfeed_video.py
