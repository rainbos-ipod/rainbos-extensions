# Custom EQ

Adds a Custom preset to Settings > EQ and a Custom EQ item to Settings, after EQ, which opens a list of five bands. Select on a band
raises its gain by 3 dB, from +12 dB round to -12 dB. Choosing Custom in Settings > EQ plays every track through the
bands; a change made while Custom is chosen applies to what is playing.

## The design

| Band | Centre | Shape |
|---|---|---|
| 1 | 60 Hz | peaking, one octave wide |
| 2 | 250 Hz | peaking, one octave wide |
| 3 | 1 kHz | peaking, one octave wide |
| 4 | 4 kHz | peaking, one octave wide |
| 5 | 16 kHz | peaking, one octave wide |

Each band is the peaking filter of Robert Bristow-Johnson's Audio EQ Cookbook with Q = 1.414, one octave between
the boost's -3 dB points, at -12, -9, -6, -3, 0, +3, +6, +9 or +12 dB. A band at 0 dB uses no filter. Two octaves
apart, one band's skirt moves its neighbour's centre by at most 1.1 dB, with neighbours at +12 and -12 dB.

Choices, and why:

- **Five bands and 3 dB steps** because Apple's EQ runs at most five filters, and the filter numbers a preset can
  name stop at 96. Five bands at eight non-zero gains are 40 records, numbers 55 to 94. Steps of 2 dB would need
  60 and don't fit.
- **The bands are Apple's filters.** The extension copies Apple's 55 records into a table of its own, appends its 40
  (`records.h`, written by `gen_records.py`), and points Apple's table word `0x1041b5b8` and count `0x103925d8` at
  them, as [the audio path findings](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/audio-path-and-eq.md) suggest.
  Apple's loader then fills the EQ block as for any preset, so the core's pre-cut
  ([ticket 0069](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md)) lowers a boost by its peak and Custom never clips. The codec's bass and
  treble are not used.
- **Custom sits with Apple's presets.** After each library load, at the new site `site_eq_presets_made`
  (`0x98134`, the end of `0x980bc`), the extension adds a node named Custom to Apple's preset list through
  `0xbaa5c`, which keeps the list in name order, so Custom appears between Classical and Dance. Its first five
  values are the bands' filter numbers. Apple applies Custom exactly as its own presets: by name, from the node, at
  each track start. Changing a band updates the node and, when Custom is the chosen preset, chooses it again
  through `0xc5cf0`, as Settings > EQ does.
- **The band list is one of the core's lists** ([API 1.3](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md#lists)), on Apple's Artists screen
  `0x2610`. The core answers the rows from the extension's text, calls the extension on Select, and closes the list
  on Menu or whenever an Artists list opens. After a Select, `redraw_row` highlights the same row again, which
  redraws it with its new text and keeps the highlight where it is. Rows show Apple's arrow, which the screen draws
  for every row. The list was the extension's own until ticket 0075 moved it into the core, so that other
  extensions' lists can share the screen.
- **The gains live in `RainbOS\customeq.set`,** 12 bytes: `RCE1`, the five gains packed four bits each, and their
  complement. A missing, short or damaged file reads as every band at 0 dB. Every Select saves, as the other
  extensions' settings do, and nothing is written on FireWire or USB power, as in the core.
- **The Settings item shows Apple's arrow and no value,** as EQ and the other rows that open something do; the values
  are on the list it opens. Apple draws a Settings row's right-hand side from `'Str '` and `'BMap'` looked up with
  the item's word 6. The item's word 6 is `0x25ae`, About's: `'BMap'` `0x25ae` is the arrow and no `'Str '` has that
  ID. A
  value from `register_value` would show no arrow, because the core answers no `'BMap'`.
- **Custom chosen stays chosen over a restart.** Apple saves the choice by name in `iPod_Control\Device\Preferences`
  (a counted UTF-16 name at file offset `0x8ea`). At start-up the first library load makes the player before the
  core loads extensions, and the player clears a name no preset has (`0x4b114`), so Apple alone would boot with
  EQ off. The extension reads the name from the file at start-up; if it is Custom, it puts it back in Apple's
  mirror (library `+8`) once Custom is in the list and chooses Custom through `0xc5cf0`.

With the extension removed, Settings has no Custom EQ item, Settings > EQ has no Custom, and Apple's table is its
own, so the player is the core alone. If Preferences name Custom when the extension is gone, Apple finds no
preset of that name at start-up and boots with EQ off.

## What it costs

Each band away from 0 dB is one software stage, 1.3 million instructions a second on the CPU by ticket 0048's
measurement, so all five cost about 6.5 million on top of the EQ's own 1.3 million: the CPU at about 23% in the
emulator while playing AAC at 256 kb/s. The image is about 5 KiB and the table 3.8 KiB.

## Test

```sh
python3 custom-eq/test_custom_eq.py
```

It needs what `core/test_e2e.py` needs and a rainbow-emu with `record` (00e3a7c or later), and takes about a minute.
On testlib disks whose songs are -6 dBFS sines at each band's centre it sets the bands to +12, -6, +6, -12 and +3 dB,
chooses Custom and records each tone: each band plays what it asks for, within the skirts' 1 dB, lowered by the
pre-cut, and within 0.2 dB of the design's response. Every band at +12 dB plays each tone without a clipped
sample. A change made while a song plays applies to the songs that follow. A restart shows the same list, still has Custom
chosen in Settings > EQ, and plays the same level with nothing chosen again; R & B chosen with the core alone stays
chosen too. The disk with the extension deleted shows the same Settings and Settings > EQ as the core alone, and
plays R & B the same, sample for sample. The Settings screens are checked against screens checked by eye, and the
Custom EQ row's arrow against the EQ row's.

`gen_records.py` writes `records.h` from the table above; run it after changing the design.

## On the mini 2G

The same source builds for the mini 2G's 1.4.1 against rainbos-mini's `sdk/`. The mini plays Apple's EQ through its
first filter table, `0x103925c0`, 54 software biquads and the empty record: `0x14ab38` picks the second, the 4G's,
only for hardware IDs 5, 6, 8 and 9, and the mini is 7. Its WM8711 has no bass or treble, so no preset uses the codec.
`sdk/apple.ld` names that table, its count `0x103925bc` and the table word `0x1041ac48`; Custom copies those 55
records and appends its 40, as on the 4G mono.

```sh
RAINBOS_MODEL=ipod-mini-2g python3 custom-eq/test_custom_eq.py
```

runs the suite on rainbow-emu's mini 2G. It needs the core's pre-cut and `core/test_eq.py`, which rainbos-mini has from
ticket 0229. R & B plays its 1 kHz tone at -1.19 dB there, from the first table's filters 40 to 42, lowered by the
same 7.4 dB pre-cut.

## On the Video

The same source builds for the iPod Video 5G and 5.5G against rainbos-video's `sdk/` (ticket 0243). 1.3 keeps the
preset list, the preset and node layout, the player's preset name and the Preferences offset of 3.1.1; its EQ reads
the other of Apple's two 55-record tables, `0x1082375c`, and the extension copies and extends that one, as
`apple_eq_filters` in the Video's `apple.ld` names it. The Settings row shows the Video's arrow, About's `0x5ecc`,
and the band list is the core's list on 1.3's screens (ticket 0244). The RainbOS Video core lowers a boost by its
peak as the 4G core does (ticket 0242). The Video suite runs the same checks on the model `RAINBOS_MODEL` names:

    RAINBOS_MODEL=ipod-video-5g python3 custom-eq/test_custom_eq_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 custom-eq/test_custom_eq_video.py
