# Gapless

Plays an album from one track into the next with no silence and no fade. Turned on and off in Settings, after
Repeat. It builds on the findings of [ticket 0049](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/gapless-between-tracks.md), whose stub
in `research/0049-gapless/stub/` it grew from.

## What stands between two tracks on stock

The engine on the COP plays a track until its decoder reaches the end of the file, then waits in the end-of-file
drain `0x116e94` until its ring of 8 output slots (209 ms) is empty and enters state 2, in which the TX plays
silence. The interface on the CPU looks only on its music tick, every 500 ms, and then sends play command 5, which
fades and stops the output and rebuilds it for the next track. In the emulator (rainbow-emu `e03179f`) that left 49
to 425 ms of silence at a join. MP3 and AAC tracks add their codecs' lead and tail.

## What Gapless changes

Eighteen hooks, each an ordinary extension hook (`site_gl_*` in `sdk/apple.ld`); no handler changes control flow other
than through registers.

| Hook | Site | What it does with Gapless on |
|---|---|---|
| `on_request` | `0x89d80` | the tick's look at each request: within 2 s of its end, mark the tick near |
| `on_tick` | `0x81050` | the tick's timer: 20 ms while near, and for half a second after a track starts or ends; otherwise Apple's 500 ms |
| `on_prefs_save` | `0xa79e8` | while near, the once-a-play Preferences save waits for a later tick |
| `on_eof_drain` | `0x116eac` | the end-of-file drain waits as on stock until the ring holds 2 slots (3 for a trimmed track), then stops waiting and arms the handoff |
| `on_tx_mode` | `0x123f9c` | while armed, the TX does not read state 2 as stopped, so the ring keeps playing |
| `on_command` | `0x116774` | while armed, play passes; an EQ preset or EQ flags command that changes nothing becomes a no-op, so the EQ keeps its filter state across the join; anything else plays the ring out and disarms. Any command but those stops trimming the track playing, since it may have moved the decoder |
| `on_play_stop` | `0x116e30` | while armed, the play command neither fades, stops nor marks the output stopped |
| `on_output_mode` | `0x116000` | while armed, the track set-up keeps the output's pointers and FIFO |
| `on_ring_setup` | `0x14ceec` | while armed, the track set-up keeps the ring and its queued slots |
| `on_track_start`, `on_track_started` | `0x116480`, `0x11648c` | while armed, the decoder-output counters and the running flag carry across; the handoff ends. The output worker's next slot is the new track's first, and gets its trim |
| `on_other_decoder` | `0x115f60` | a track that needs another decoder plays the ring out first; that join keeps stock's gap |
| `on_wav_short`, `on_worker_dsp`, `on_worker_bytes` | `0x4f0d0`, `0x15a8c4`, `0x15a8cc` | a WAV track's last, short slot goes through the DSP and out with only its real frames, not the zeros the decoder pads it with; an MP3 or AAC slot with only its audible frames |
| `on_mp3_open` | `0xdb594` | the MP3 decoder's open has read the track's first bytes: skip a leading `Info` or `Xing` frame and take the delay and count from the database or the LAME tag |
| `on_aac_open` | `0xdbe78` | the AAC decoder's open has opened the file: take the delay and count from the database or `iTunSMPB` |
| `on_import` | `0xb693c` | the importer has made a track's record: keep the `mhit`'s delay and sample count if it has them (on or off) |

The core's WAV fix (`WAV_FIXES` in `core/build.py`) makes the WAV decoder read each track's last 1,152 frames,
which stock drops; Gapless only trims the padding of that last slot.

With Gapless off, `on_request`, `on_eof_drain`, `on_wav_short`, `on_mp3_open` and `on_aac_open` do nothing, so
nothing arms, nothing is noted or trimmed and the tick keeps Apple's period: the joins are the core's, which are
stock's but for the WAV fix. Turning Gapless off during a handoff lets the handoff finish.

The state both cores touch, the armed flag, the WAV note, the trim, the database's timings and the switch, is read and
written through SDRAM's uncached window at `0x10000000`, since the COP and the CPU each have a cache. The emulator does
not model the caches, so only the player can show that this is enough.

### Near a join

The drain waits as on stock until 2 slots, 52 ms, are left, so for most of the last 200 ms of a track the interface
still shows it, and Next and Play act on it as on stock: Next starts the next track (now with no gap), and Play
pauses and, pressed again, plays the finished track again from its start. In those last 52 ms the interface already
shows the next track, so Next skips it and Play resumes in it. The 52 ms has to cover the 20 ms tick and the next
track's set-up, 1 to 7 ms in the emulator. A trimmed MP3 or AAC track's last slot is short and part of it waits for
the next track, so the drain stops waiting one slot earlier, at 3 slots, about 70 ms.

A held Next acts when it is let go, a skip in the emulator. Let go before the join, it skips as on stock. Held across
a join, stock drops it, and with Gapless it skips the track playing when it is let go.

### MP3 and AAC: trimming

Each MP3 and AAC track carries its encoder's delay before the music and padding after it, and Apple's decoders add
their own: the MP3 decoder plays a LAME file's `Info` frame as 1,152 frames of silence and its synthesis latency of
529 frames; the AAC decoder starts at the second packet, so it skips 1,024 frames of the delay. Gapless reads each
track's numbers when its decoder opens it, from the file the decoder is reading anyway, so a new song needs nothing
from the installer:

- **The database first.** If the track's `mhit` holds a non-zero sample count (`+ 0xbc`, 8 bytes) and a delay
  (`+ 0xb8`) or padding (`+ 0xc8`), as iTunes and iOpenPod's gapless option write them, those are used and the file
  is not parsed. The importer keeps them for up to 1,024 tracks, 12 KB; the others are read from their files.
- **MP3: LAME's tag.** The open reads the first 2,048 bytes after any ID3 tag; if they start with an `Info` or `Xing`
  frame whose LAME tag passes its CRC, its delay and padding (12 bits each) and the frame count give the delay and
  the count. The `Info` frame itself never plays: the audio offset moves past it, so the decoder starts at the music's
  first frame. The lead is then `delay + 529` frames.
- **AAC: `iTunSMPB`.** The open walks `moov/udta/meta/ilst` through the engine's file reader to the `----` item named
  `iTunSMPB` and reads its delay, padding and count (hexadecimal), then seeks the reader back to the start. The lead
  is `delay - 1024`.

The output worker on the CPU sees every decoded slot in order before the DSP. From the track's first slot it counts
the track's decoded frames and keeps only `count` frames after the lead, moved to the slot's start, so the DSP, the
EQ and the output see one continuous signal. A slot may not be empty, and a track's first slot may be entirely lead
(an AAC track's 1,088 frames is more than its 1,024-frame slot), so the slot holding a track's last audible frame
holds back up to 512 of them, half its frames at most, when the playing queue has a track after it; the next slot
plays them first. At the end of an album nothing is held back. A track that starts the output, the first of a play
or after a skip, plays its lead as stock does: a short first slot made the output play 1,152 frames twice. Its
padding is still trimmed. A track opened at a position, or any engine command but play and the EQ's during a track,
turns trimming off for that track.

In the emulator, on a two-tone signal split into four tracks, MP3 (LAME 4.0, 320 kb/s) and AAC (`afconvert`, 256 kb/s,
`iTunSMPB`) albums play every frame once, in order, with no gap: the recording matches the signal within the codecs'
own error at every join, and the MP3 album without LAME tags but with the timing in its database plays the same.

On the player, still to check: whether short slots, down to one frame, play cleanly (ipod-enhanced's player builds
keep at least 512 frames and 128-frame multiples, R), and the cost of walking an AAC file's atoms when its `moov`
comes after the audio.

## The setting

Settings > Gapless, after Repeat, shows Apple's Off or On and flips on Select, through the core's API 1.2
(`add_setting`, `register_value`). The value is kept in `RainbOS\gapless.set`: the magic `RGL1`, the value and its
complement. A missing or foreign file reads as Off. As the core does, it writes nothing on FireWire or USB power. At
boot it logs `gapless: Gapless after Repeat, On` or `Off` to `RainbOS/load.txt`.

## Test

```sh
(cd research/0049-gapless/probe && cargo build --release)
python3 gapless/test_gapless.py
```

Needs what `core/test_e2e.py` needs, ticket 0049's probe, which builds the albums, `lame` and macOS's `afconvert`.
It boots 20 runs in rainbow-emu, about 40 s, and records the I2S output with `record`. The WAV album is one signal
split into four tracks of 44,417, 30,011, 52,000 and 40,000 frames, each frame carrying its own frame number, so a
recording shows which source frame played when. The lossy albums split a two-tone signal (440 Hz and 1,013 Hz) the
same way, as MP3 with LAME tags, as MP3 without them but with the timing in the database, and as AAC with
`iTunSMPB`.

- Gapless on: every source frame plays once, in order, with nothing between the tracks; again after a restart.
- Gapless off: the core's joins, each track whole and silence between them; stock plays the same, each track 1,152
  frames short.
- R & B: the split album with Gapless on is sample for sample the same audio played as one track.
- Next and Play twice in the last 200 ms of the first track, and a held Next let go there: the same frames in the same order as
  the core without Gapless.
- Settings with Gapless Off and On: only the value on its row changes; a restart shows On.
- MP3 and AAC with Gapless on: from where the first frame plays, every window of 1,024 frames matches the signal
  within an RMS difference of 300. The codecs' own error reaches about 210 where a track starts (ffmpeg's decoding
  of the same files agrees) and stays under 60 elsewhere; one frame missing or played twice leaves about 890 in every
  window after it, a gap far more.
- MP3 and AAC with Gapless off: every non-zero frame the same, in the same order, as the core without Gapless.

A disk an earlier run saved holds Apple's Preferences, so it boots past the language screen; the runs on the disk
the On run saved wait instead of pressing Select there.

## On the mini 2G

The same source builds for the mini 2G's 1.4.1 against rainbos-mini's `sdk/`, whose 18 sites ticket 0176 matched to
3.1.1's instruction for instruction. The port added one name, `apple_preferences`, `0x103c9948` on 1.4.1.

```sh
RAINBOS_MODEL=ipod-mini-2g python3 gapless/test_gapless.py
```

runs the suite on rainbow-emu's mini 2G, with ticket 0049's probe from rainbos-4g's `research/` (or
`RAINBOW_GAPLESS_PROBE`). With rainbos-mini's core and its WAV fix (ticket 0229) every check passes. On a core without
the WAV fix the core and Gapless off are expected to lose each track's last slot, as stock does.
