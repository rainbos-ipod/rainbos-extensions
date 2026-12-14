# Search

On an iPod Video 5G or 5G Rev A, Music gains Apple's own Search, as on the 5.5G: turn the wheel to pick letters, and
the songs and albums whose names hold them list above the letters as you type. DONE opens the results, and Select
plays a song from them. It is Apple's Search, unchanged; this extension only stops Apple's software hiding it. On a
5.5G it does nothing, since Search is already there. It builds for `ipod-video-5g` only, against
[rainbos-video](https://github.com/rainbos-ipod/rainbos-video) (tracker ticket 0245).

## How it works

Apple's RetailOS 1.3 is one program for every Video and holds Search on all of them. Before it shows Search it asks
one gate, `apple_search_shown` in rainbos-video's `sdk/apple.ld`. The gate reads the hardware version Apple's boot
loader copies from the player's flash, and answers no when the generation is 0xb, the Video, and the board revision
is below 0x11, which is the 5G and 5G Rev A. Everything that shows Search asks it: the Music menu, which adds its
Search rows when the answer is yes, Settings > Main Menu's Search item, and one more caller through a table. The
Music menu starts Search's helper task whatever the answer, so the code behind the rows runs on a 5G too.

`rainbos_init` asks the gate first. If it already says yes, the player is a 5.5G: the extension writes nothing and
logs `search: this player already shows Search; nothing changed`. Otherwise it changes the gate's no for the 5G,
`apple_search_5g_no`, the instruction `movlo r0, #0`, into `movlo r0, #1` through the core's `patch_word`, and logs
`search: Search shows in Music`. `patch_word` checks the word holds Apple's instruction first; if it doesn't, nothing
is written and the log says `search: the Search gate is not stock; Search left hidden`. The extension has no hooks.

Other ways were weighed. Changing the hardware version Apple keeps would also change what more than 50 other call
sites read, one of which picks the disk's block size. Patching each caller takes more words, one of them in a table, and
misses any caller not yet found. Writing the change into the firmware at install time would make Search part of the
core rather than a feature you can remove. The gate's one word reaches every caller and nothing else.

The gate's no is the only change. The 5G's hardware version still answers every other question as before.

## What it costs

264 bytes of extension and no memory at run time. Whether Search is quick enough on a 5G's library and memory, and
whether its index of a large library fits, has not been tried on a player: the 30 GB 5G has 32 MB, as the 30 GB 5.5G
does, which ships with Search.

## Test

```sh
python3 search/test_search.py
```

The Video's extensions build against rainbos-video: the test sets `RAINBOS_MODEL` to `ipod-video-5g` unless it names
another Video, and skips when it names a model that isn't one. `RAINBOS_VIDEO_FIRMWARE` names a rainbos-video
checkout, else `../rainbos-video`. Needs what rainbos-video's `core/test_e2e.py` needs: Apple's `Firmware-13.6.3` and
`Firmware-25.6.3`, a built rainbow-emu and rainbos-tools' testlib. It boots five runs in rainbow-emu at once, about four
minutes in all: Apple's 1.3, the core alone, and the core with Search on a 5G board, and Apple's 1.3 and the core with
Search on a 5.5G board. On the 5G board without the extension Music has no Search; with it, Music, Search with "a"
typed, Search Results and the first result's Now Playing must each be the same screen as Apple's 1.3 shows on the 5.5G
board. On the 5.5G board, the same four screens with the extension must equal Apple's.
