# Volume Limit

Caps how loud the headphones can go. Settings > Volume Limit, after EQ, shows the limit, Off or a percent of the
volume bar, and opens a list of Off and 95% down to 50%. Choosing a row applies it at once to what is playing; Menu
goes back and saves. No track's volume adjustment, no EQ preset and no other extension takes the headphones past the
limit, and no sample changes. The dock's line out is left alone. It is designed in ticket 0203 and built in ticket
0208; the findings are in the firmware repository's
[Volume Limit research](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/volume-limit.md).

## How it works

3.1.1 sets the volume as the WM8975 codec's analog headphone gain, `LOUT1VOL` and `ROUT1VOL` (registers 2 and 3),
in 1 dB steps with `0x79` at 0 dB. That gain comes after the DAC, so after Apple's EQ, the core's EQ pre-cut, Custom
EQ, Mono Audio and Crossfeed. Two things hold the limit:

- **The cap, the guarantee.** A hook at `site_codec_write`, `0x16047c` in Apple's codec register write `0x160478`,
  sees every register write from every caller: the driver in `r0`, the register in `r1`, the 9-bit value in `r2`.
  When the register is one of the driver's headphone registers, its bytes `+0xa` and `+0xb`, and the gain bits
  (`value & 0x7f`) are not mute (`0x30` or more) and above the limit's register, it writes the limit's register in
  their place, keeping the zero-cross and update bits. The line out's registers (driver `+0x29` and `+0x2a`) and
  every other register pass untouched. With the limit Off it returns at once, so the codec gets stock's writes.
- **Apple's ceiling, so quieter stays quieter.** 3.1.1 clamps each volume request to a ceiling at preferences
  `+0xb48`, 256 or 216 on EU players, before it applies a track's volume adjustment. The extension lowers it to the
  limit's level, and Now Playing's copy of it at the interface object's `+0x184c`, so a track at -50% plays at half
  the limit, not half the top. On an EU player a limit above Apple's 216 leaves Apple's.

A lower limit reaches a playing song at once: the extension spoils the codec driver's cache of the last headphone
input (`0x1039052e`, set to `0xffff`) and calls Apple's volume setter `0xa9d30(audio, level, balance, 1)` with the
level and balance Apple holds, so the driver writes the gain even when the level it gets has not changed, as with a
boosted track at the top, and the hook caps it. It does that only when a track is loaded (audio `+0x2a8`); otherwise
Apple's next write, when a song starts, is capped. A higher limit writes nothing until the wheel moves, so the music
never jumps louder.

## The levels

The volume bar is linear in decibels: Apple turns a level of 0 to 256 into the register `0x3e + 59 * (level / 2) /
121` (`0x14fae0`, mode 2), about 0.24 dB a unit. A limit's level is its percent of 256, and its register is what
Apple writes for that level, so at the top of the wheel a track with no adjustment plays exactly at the limit.

| Limit | Level | Register | Gain | From the top |
|---|---|---|---|---|
| Off | 256 (216 on EU players) | `0x7b` (`0x72`) | +2 dB (-7 dB) | 0 dB |
| 95% | 243 | `0x79` | 0 dB | -2 dB |
| 90% | 230 | `0x76` | -3 dB | -5 dB |
| 85% | 217 | `0x72` | -7 dB | -9 dB, the EU top |
| 80% | 204 | `0x6f` | -10 dB | -12 dB |
| 75% | 192 | `0x6c` | -13 dB | -15 dB |
| 70% | 179 | `0x69` | -16 dB | -18 dB |
| 65% | 166 | `0x66` | -19 dB | -21 dB |
| 60% | 153 | `0x63` | -22 dB | -24 dB |
| 55% | 140 | `0x60` | -25 dB | -27 dB |
| 50% | 128 | `0x5d` | -28 dB | -30 dB |

Apple's top is `0x7b`, not `0x7c`, because the codec driver's input is clamped to 127 (`0xdce70`). A limit bounds
the iPod's output; how loud that is depends on the headphones.

## The setting

The Settings row shows Apple's Off, in the chosen language, or the percent, through API 1.2's `register_value`, and
opens the list through API 1.3. The chosen row carries a check mark, U+221A, which Apple's font draws as the check
mark of Mac menus (it has no U+2713). Now Playing's bar is drawn to the ceiling's copy, so with a limit the bar is
full at the limit, as it is at 216 on an EU player, and the wheel's request goes on above it with no change in sound.

The limit is kept in two files, `RainbOS\vollim0.set` and `RainbOS\vollim1.set`, each 20 bytes: the magic `RVL1`, a
generation and its complement, the percent (0 for Off) and its complement. At start-up the newest good copy wins. A
save writes the other file with the next generation, so a torn write leaves the previous limit, and the list saves
once when it closes, not at each row. With no good copy the limit is Off. As the core does, it writes nothing on
FireWire or USB power; a change made on a charger holds until the next restart.

Settings > Reset All Settings sets the limit back to Off, as it sets Apple's own settings back (ticket 0211). A hook
at `site_reset_all_settings`, `0xbec8c` in the native behind Reset, runs as Reset is chosen, before Apple puts its
preferences back to their defaults. It lifts the cap and puts Apple's ceiling and the bar's copy back to Apple's,
since Apple's reset clears its preferences only up to `+0xb44` and leaves the ceiling at `+0xb48` where the
extension lowered it. When a limit was saved, it writes Off to the other file and then to the first, so both hold
Off and a torn second write still leaves Off. On FireWire or USB power it writes nothing, logs `volume-limit: Reset
All Settings, Off not saved`, and the saved limit comes back at the next restart. A song playing through the reset
keeps its gain until the wheel moves, as with any higher limit.

At boot it logs to `RainbOS/load.txt` `volume-limit: Volume Limit after EQ, 70% (register 0x69)` or `... Off`, and
`volume-limit: RainbOS\vollim0.set and vollim1.set hold no good copy; Volume Limit Off` when the files are there but
neither is good.

## Apple addresses it relies on

| Address | What | Found |
|---|---|---|
| `0x16047c` | `site_codec_write`, in `0x160478(driver, register, value)` after its push; `mov r5, r0` | disassembly; the emulator's codec log |
| `0xbec8c` | `site_reset_all_settings`, in `0xbec88(interface)`, the native Reset runs, after its push; `mov r4, r0` | the native calls a Reset makes, traced in the emulator; its only reference is the function table |
| driver `+0xa`, `+0xb` | the headphone registers, 2 and 3 | `0x14fae0` mode 2 writes them |
| `0x1041f138` | Apple's interface object, set before the extensions load | a RAM search at start-up, then its 69 users |
| interface `+0x18` | the preferences object; `+0xb48` the ceiling, `+4` the audio object | `0xb5408`, `0x7048c`; emulator |
| interface `+0x184c` | the bar's copy of the ceiling, taken by `0x8ccb8` once at start-up, after the extensions load | emulator screenshots |
| audio `+0x2770`, `+0x2774`, `+0x2a8` | the level, the balance and the playing entry | `0xa9d50`, `0x43dd0` |
| `0xa9d30` | `apple_volume_set(audio, level, balance, force)` | the wheel's path |
| `0x1039052e` | the codec driver's cache of the last headphone input | `0x14fae0` mode 2 |

## What it costs

The codec hook runs at each codec register write: none in steady playback, two each time the volume changes. The
reset hook runs once per Reset. It takes 3,760 bytes of heap, no fast RAM and no audio stage.

## Test

```sh
python3 volume-limit/test_volume_limit.py
```

It needs a rainbow-emu with the WM8975 headphone-gain model, its codec log and `--policy-flags` (ticket 0208), and a
testlib with `--full-scale` and `--volume`. On 0 dBFS tones it checks that the headphones get the limit's level within
0.5 dB at the top of the wheel with Off and three limits; that +100% tracks never pass the limit, at the first-boot
volume or the top, and -50% tracks stay below it; that a lower limit reaches a playing song within a slot of Select's
release and a higher one waits for the wheel; that with Off the codec log of a play, a pause and the next track is
stock's write for write; that the I2S
output is the same with and without the limit under Flat, R & B and Custom EQ; that the setting survives a restart,
alternates files, survives a torn write and reads two damaged files as Off; that an EU player's lower ceiling stays;
that Reset All Settings sets 70% back to Off on the screen, in both files and at the codec, where the top of the wheel
reaches Apple's `0x7b`, and that it stays Off after a restart, while Cancel keeps 70% across a restart; and the
screens.

## On the mini 2G

The same source builds for the mini 2G's 1.4.1 against rainbos-mini's `sdk/`. 1.4.1 drives the mini's WM8711 with its
own two functions; the copies of 3.1.1's WM8975 functions in its image never run. The headphone path is 3.1.1's up to
the driver: `0x146440` mode 2 makes the register from the left input alone with 3.1.1's arithmetic and writes register
2 once, with `0x180`, so that the codec's LRHPBOTH bit sets the right channel too.

| Address on 1.4.1 | What | Found |
|---|---|---|
| `0x156e5c` | `site_codec_write`, in the WM8711 write `0x156e58(driver, register, value)` after its push; `mov r4, r0` | disassembly; the emulator's codec log |
| `0xb81fc` | `site_reset_all_settings`, in `0xb81f8`; `mov r4, r0` | masked match of `0xbec8c` |
| driver `+0xa`, `+0xb` | the headphone registers, 2 and 3 | `0x146440` and `0x156e58`; read in the emulator |
| `0x1041e7b4` | Apple's interface object | 61 loads of 3.1.1's word, mapped, agree |
| `0xa4008` | `apple_volume_set` | masked match of `0xa9d30` |
| `0x14503dc8` | `apple_codec_hp_cache`, the static driver `0x14503d54`'s `+0x74`: the last register `0x146440` wrote, which it does not write again while it equals | `0x146440` |

The offsets in the interface, preferences and audio objects are 3.1.1's. A lower limit reaches a playing song because
the extension writes `0xffff` to the low half of `apple_codec_hp_cache`, which then matches no register, so the
driver writes the register again and the hook caps it, as on the 4G mono. Balance (ticket 0232) writes register 3
through `0x156e58` too, so the cap holds there as well.

```sh
RAINBOS_MODEL=ipod-mini-2g python3 volume-limit/test_volume_limit.py
```

runs the suite on rainbow-emu's mini 2G through its WM8711 headphone model. Each change of volume is one register
write there where the 4G mono's is two, an input of 0 is register `0x2f` where the 4G mono's is 0, and the codec's
set-up write of `0x180` at start-up is left out of the gain writes. It needs `core/test_eq.py`, which rainbos-mini gets
in ticket 0229. Volume Limit's title is cut to "Volume Li…" on the 138-pixel screen, as Apple cuts any long title.
