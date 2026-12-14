# Balance

Turns the left or the right headphone down, for the iPod mini 2G only. Settings > Balance, after Sound Check, shows
Center or the ear turned down, and opens a list from Right -12 dB at the top, through Center, to Left -12 dB at the
bottom: turning the wheel clockwise moves the sound to the right. Choosing a row applies it at once to what is
playing; Menu goes back and saves. Balance only ever turns an ear down, so it never makes the music louder, and with
Volume Limit neither ear passes the limit. The dock's line out is left alone. Ticket 0232; options in ticket 0175.

## Why the mini

The mini's codec, a WM8711, has a headphone gain for each ear: `LHPVOL` (R2) and `RHPVOL` (R3), 1 dB a step with
`0x79` at 0 dB and mute below `0x30`. Bit 8 of either, `LRHPBOTH` or `RLHPBOTH`, writes the same gain to the other
ear too. 1.4.1 uses that bit and never writes R3, so both ears always get one gain. Balance gives each ear its own.
The 4G mono's WM8975 has two headphone gains as well; ticket 0232 asks for the mini only.

## How it works

1.4.1 sets the volume as the headphone gain, after the DAC, so after Apple's EQ and every RainbOS audio stage. The
path, from 1.4.1's code (V) and rainbow-emu (E):

| Step | Code | Does |
|---|---|---|
| 1 | Now Playing's wheel, `0xc7588` | calls `0xa4008(audio, level, 50, 1)`: Apple's balance is always 50 (E: every wheel step) |
| 2 | `0xa4028` | clamps the level to the ceiling, preferences `+0xb48`, and stores the level and balance at audio `+0x2770` and `+0x2774` |
| 3 | `0x43580` | the gain: the level times the track's volume adjustment, clamped to 512, then Apple's balance split, which only ever cuts one side |
| 4 | `0x146424` | posts the gain to the codec driver's task |
| 5 | `0x146440(driver, 2, left, right)`, mode 2 | turns the left input alone into a register value, `0x2f` for 0 or else `0x3e + 59 v / 121` plus the trim half-word `0x10412a20`, clamped to `0x2f` to `0x7f`; returns if it equals the cache at driver `+0x74`; else stores it there and writes `value \| 0x180` to register `[driver + 0xa]`, R2 |
| 6 | `0x156e58(driver, register, value)` | sends a 9-bit register value over I2C and keeps a shadow at driver `+0x4c`; with bit 8 on R2 or R3 it shadows both |

So Apple's own balance cannot reach the ears: the wheel resets it to 50 at every step, and mode 2 drops the right
input. (`0x1465a4`, which 3.1.1's mode 2 `0x14fae0` matches by code, is the WM8975's copy and never runs on the
mini; its register write `0x156f10` neither.)

The hook is at `site_balance_hp_left`, `0x1464f8` in mode 2 (`ldrh r2, [sp, #4]`): the R2 value is built at the
site's `sp + 4` and the driver is in `r4`. When a balance is set and the value is not a mute, the handler

1. works out the ear turned down: Apple's gain, no higher than the gain Apple's ceiling gives
   (`0x3e + 59 * min(ceiling / 2, 127) / 121`), less the row's decibels, and never below `0x30`;
2. sends R3, register `[driver + 0xb]`, the right ear's gain through Apple's register write `0x156e58`, with
   `LRHPBOTH` clear;
3. clears `LRHPBOTH` in Apple's R2 value and puts the left ear's gain in it, which Apple then sends.

At Center, and for a mute, the handler changes nothing, so the codec gets stock's writes.

A new balance reaches the codec. Once the hook has seen the driver, every change sets mode 2's cache at driver
`+0x74` to `0xffffffff`, so that mode 2's next write goes through though its input has not changed. Mode 2 stores
its gain there before the hook runs, so without that a balance chosen between songs would wait for the wheel: the
next song starts at the same gain and mode 2 skips the write. While a track is loaded (audio `+0x2a8`) it also calls
Apple's volume setter `0xa4008(audio, level, balance, 1)` with the level and balance Apple holds, as Volume Limit
does for a lower limit, so the playing song changes at once; otherwise the next song's first write carries it.

## With Volume Limit

Both act on the headphone gain, so the design keeps them apart:

- They take different hook sites: Volume Limit the register write `0x156e58` (`site_codec_write`, ticket 0230),
  Balance mode 2. A site takes one hook, so the core would refuse the second extension at the same site.
- Balance sends both registers through `0x156e58`, so Volume Limit's cap applies to each ear after Balance.
- Balance only turns an ear down. With a limit, Apple's ceiling is the limit's level, so the ear turned down starts
  from the limit's register when a boosted track asks for more: the louder ear is capped at the limit and the other
  is the row's decibels below it, rather than both at the limit.

## The setting

The Settings row shows the chosen row's text through `register_value`, and opens the list through `open_list`. The
chosen row carries U+221A, which Apple's font draws as a check mark. The labels are in English only.

The balance is kept in two files, `RainbOS\balance0.set` and `RainbOS\balance1.set`, each 20 bytes: the magic `RBL1`,
a generation and its complement, the step in dB as a signed word (below 0 the right ear down, 0 Center) and its
complement. At start-up the newest good copy wins; a save writes the other file with the next generation, so a torn
write leaves the previous balance; the list saves once when it closes. With no good copy the balance is Center. As
the core does, it writes nothing on FireWire or USB power. Settings > Reset All Settings leaves the balance: the
reset's hook site, `site_reset_all_settings`, is Volume Limit's, and a site takes one hook.

At boot it logs to `RainbOS/load.txt` `balance: Balance after Sound Check, Left -6 dB` or `... Center`, and
`balance: RainbOS\balance0.set and balance1.set hold no good copy; Balance at Center` when the files are there but
unreadable.

## Apple's addresses

All in rainbos-mini's `sdk/apple.ld`: `site_balance_hp_left` (`0x1464f8`), `apple_wm8711_write` (`0x156e58`),
`apple_interface` (`0x1041e7b4`, the interface object; its `+0x18` is the preferences object, whose `+4` is the
audio object and `+0xb48` the ceiling) and `apple_volume_set` (`0xa4008`). The functions were found by matching
3.1.1's volume path (`0xa9d30`, `0xa9d50`, `0x43dd0`, `0x14f960`, `0x14fae0`, `0x160478`) into 1.4.1 by masked
instruction runs, as rainbos-mini's address map does, then read; the interface word by the vote of 61 loads; the
offsets and the wheel's balance in rainbow-emu. Pixo Plus hooks the same mode 2 function, at `0x146440`, for its
balance (R).

## Test

`RAINBOS_MODEL=ipod-mini-2g python3 balance/test_balance.py` (it sets the model itself when unset). It checks
Center against stock write for write, every row's level in each ear within 0.1 dB, a restart, a torn and a damaged
file, a boosted track at the top, and, when the firmware and Volume Limit are built for the mini, the two together
under the limit. Not run on a player: the WM8711's real gain steps, clicks when the gain changes, and the dock.
