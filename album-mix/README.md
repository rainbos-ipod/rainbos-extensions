# Album Mix

Adds Album Mix, an On/Off item, to Settings after Shuffle. With
Shuffle set to Albums and Album Mix on, Shuffle plays the albums in a random order, each album together with its
songs shuffled. With Album Mix off, Shuffle plays as on stock: Albums plays each album whole and in order.

Apple's shuffle, `0x4b5cc`, already has the mode behind the settings byte `+0x93`, which no menu in 3.1.1 sets,
and the mode's inner shuffle had a bug that repeated some songs and lost others. The core fixes the bug; see its
[Shuffle fixes](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md). This extension only supplies the flag. Its one hook, `shuffle_albums` at
`0xd0b30`, runs as a shuffled play list starts, after Apple has loaded `+0x93` into `r3` and before it loads
`+0x92`, Albums, and puts Album Mix's value in `r3`. The extension API runs a handler before the instruction at its
site, so the hook sits on the instruction after `ldrb r3, [r0, #0x93]` at `0xd0b2c` rather than on it.

The value lives in `RainbOS\albummix.set`, 12 bytes as in [the 0046 stub](https://github.com/rainbos-ipod/rainbos-4g/tree/main/research/0046-setting-item):
`RBS1`, the value and its complement. Apple's Preferences keep `+0x93` at 0, so a stock firmware written over
RainbOS never runs the mode. Like the core, the extension writes nothing on FireWire or USB power; a change made
then holds until the next change on battery.

Choices, from [the findings](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/album-shuffle.md):

- **Smart playlists with random selection keep stock behaviour.** They call the same shuffle from `0xe26d4`, which
  reads `+0x93` the same way; hooking it too would change which songs a partly chosen album contributes, and the
  test library has no smart playlists to test it on.
- **Album Mix acts only with Shuffle set to Albums.** The row doesn't change Apple's Shuffle row, and choosing it
  doesn't reshuffle what is playing; the next shuffled play list uses it.

## Test

```sh
python3 album-mix/test_album_mix.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini with its copy of shufprobe,
`research/0231-album-mix`. Album Mix needs the core's shuffle fix, which comes to the mini with ticket 0229; until
then the mini's mix and seed-0 runs repeat and lose songs as stock 1.4.1 does.

On the iPod Video, `test_album_mix_video.py` runs instead, for the 5G or the 5.5G:

```sh
RAINBOS_MODEL=ipod-video-5g python3 album-mix/test_album_mix_video.py
RAINBOS_MODEL=ipod-video-5-5g python3 album-mix/test_album_mix_video.py
```

1.3 keeps the hidden mode behind `+0x93`, and the hook sits at `0xb4124`, after 1.3 has loaded `+0x92` into `r2` and
`+0x93` into `r3`, the reverse of 3.1.1's order; `r3` means the same. rainbos-video's core fixes the mode's inner
shuffle (ticket 0242). The suite reads the play order from Now Playing's title and album rows, as rainbos-video's
`core/test_shuffle.py` does, with the seed fixed by a test patch: Album Mix plays every album whole with its songs
shuffled, exactly as the hidden mode does with `+0x93` read as 1, and with Album Mix off Shuffle Albums plays as the
core does without the extension. It also checks the Settings row and the file over a restart.

The 4G mono's suite needs what `core/test_e2e.py` needs and ticket 0047's play-list probe, `shufprobe`, built as
[its README](https://github.com/rainbos-ipod/rainbos-4g/blob/main/research/0047-album-shuffle/README.md) says. On a 40-track library with four albums it checks
the Settings row before and after Select and over a restart against screens checked by eye, and the play lists
the firmware builds: Album Mix keeps every album together with its songs shuffled and no song repeated or missing;
Shuffle Songs and Albums give the same lists as stock 3.1.1 with the same random state; and a seed of 0 still
shuffles every song once. The Album Mix list matches the 0047 model of the fixed mode.
