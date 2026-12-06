# Gapless

Plays an album from one track into the next with no silence and no fade. Turned on and off in Settings, after
Repeat. Ticket [0077](../../../rainbow-ipod-installer/issues/features/0077-gapless-playback-in-the-emulator.md), on
the findings of [ticket 0049](../../../rainbow-ipod-installer/docs/research/gapless-between-tracks.md), whose stub
in `research/0049-gapless/stub/` it grew from.

## What stands between two tracks on stock

The engine on the COP plays a track until its decoder reaches the end of the file, then waits in the end-of-file
drain `0x116e94` until its ring of 8 output slots (209 ms) is empty and enters state 2, in which the TX plays
silence. The interface on the CPU looks only on its music tick, every 500 ms, or a second later while the tick writes
the Preferences file, and then sends play command 5, which fades and stops the output and rebuilds it for the next
track. In the emulator that left 37 ms to 1.4 s of silence at a join.

## What Gapless changes

Fifteen hooks, each an ordinary extension hook (`site_gl_*` in `sdk/apple.ld`); no handler changes control flow other
than through registers.

| Hook | Site | What it does with Gapless on |
|---|---|---|
| `on_request` | `0x89d80` | the tick's look at each request: within 2 s of its end, mark the tick near |
| `on_tick` | `0x81050` | the tick's timer: 20 ms while near, and for half a second after a track starts or ends; otherwise Apple's 500 ms |
| `on_prefs_save` | `0xa79e8` | while near, the once-a-play Preferences save waits for a later tick |
| `on_eof_drain` | `0x116eac` | the end-of-file drain waits as on stock until the ring holds 2 slots, then stops waiting and arms the handoff |
| `on_tx_mode` | `0x123f9c` | while armed, the TX does not read state 2 as stopped, so the ring keeps playing |
| `on_command` | `0x116774` | while armed, play passes; an EQ preset or EQ flags command that changes nothing becomes a no-op, so the EQ keeps its filter state across the join; anything else plays the ring out and disarms |
| `on_play_stop` | `0x116e30` | while armed, the play command neither fades, stops nor marks the output stopped |
| `on_output_mode` | `0x116000` | while armed, the track set-up keeps the output's pointers and FIFO |
| `on_ring_setup` | `0x14ceec` | while armed, the track set-up keeps the ring and its queued slots |
| `on_track_start`, `on_track_started` | `0x116480`, `0x11648c` | while armed, the decoder-output counters and the running flag carry across; the handoff ends |
| `on_other_decoder` | `0x115f60` | a track that needs another decoder plays the ring out first; that join keeps stock's gap |
| `on_wav_short`, `on_worker_dsp`, `on_worker_bytes` | `0x4f0d0`, `0x15a8c4`, `0x15a8cc` | a WAV track's last, short slot goes through the DSP and out with only its real frames, not the zeros the decoder pads it with |

The core's WAV fix (`WAV_FIXES` in `core/build.py`) makes the WAV decoder read each track's last 1,152 frames,
which stock drops; Gapless only trims the padding of that last slot.

With Gapless off, `on_request`, `on_eof_drain` and `on_wav_short` do nothing, so nothing arms, nothing is noted and
the tick keeps Apple's period: the joins are the core's, which are stock's but for the WAV fix. Turning Gapless off
during a handoff lets the handoff finish.

The state both cores touch, the armed flag, the WAV note and the switch, is read and written through SDRAM's
uncached window at `0x10000000`, since the COP and the CPU each have a cache. The emulator does not model the caches,
so only the player can show that this is enough.

### Near a join

The drain waits as on stock until 2 slots, 52 ms, are left, so for most of the last 200 ms of a track the interface
still shows it, and Next and Play act on it as on stock: Next starts the next track (now with no gap), and Play
pauses and, pressed again, plays the finished track again from its start. In those last 52 ms the interface already
shows the next track, so Next skips it and Play resumes in it. The 52 ms has to cover the 20 ms tick and the next
track's set-up, 1 to 7 ms in the emulator.

A held Next acts when it is let go, a skip in the emulator. Let go before the join, it skips as on stock. Held across
a join, stock drops it, and with Gapless it skips the track playing when it is let go.

### MP3 and AAC

They join the same way, but each track still carries its codec's lead and tail, which Gapless does not trim. In the
emulator, on ticket 0049's split tone: MP3 (LAME, 128 kb/s) joins hold 34 to 50 ms of near silence instead of the
core's 50 to 361 ms; AAC (Apple's encoder, 128 kb/s) 22 to 33 ms instead of 70 to 390 ms. See the ticket's
Resolution for what trimming needs.

## The setting

Settings > Gapless, after Repeat, shows Apple's Off or On and flips on Select, through the core's API 1.2
(`add_setting`, `register_value`). The value is kept in `RainbOS\gapless.set`: the magic `RGL1`, the value and its
complement. A missing or foreign file reads as Off. As the core does, it writes nothing on FireWire or USB power. At
boot it logs `gapless: Gapless after Repeat, On` or `Off` to `RainbOS/load.txt`.

## Test

```sh
(cd research/0049-gapless/probe && cargo build --release)
python3 extensions/gapless/test_gapless.py
```

Needs what `core/test_e2e.py` needs and ticket 0049's probe, which builds the album. It boots 13 runs in rainbow-emu,
about 40 s, and records the I2S output with `record`. The album is one signal split into four WAV tracks of 44,417,
30,011, 52,000 and 40,000 frames, each frame carrying its own frame number, so a recording shows which source frame
played when.

- Gapless on: every source frame plays once, in order, with nothing between the tracks; again after a restart.
- Gapless off: the core's joins, each track whole and silence between them; stock plays the same, each track 1,152
  frames short.
- R & B: the split album with Gapless on is sample for sample the same audio played as one track.
- Next and Play twice in the last 200 ms of the first track, and a held Next let go there: the same frames in the same order as
  the core without Gapless.
- Settings with Gapless Off and On: only the value on its row changes; a restart shows On.

In the emulator the core's report, every 10 s of uptime, stopped Apple's music tick when it comes during playback on a
disk with a `RainbOS` folder, so the next track never starts, with or without Gapless; the test starts each album
just after the report at 20 s.
