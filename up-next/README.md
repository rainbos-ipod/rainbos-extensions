# Up Next

Play Next and Play Last from any song, album or artist list, and an Up Next list of what plays next, with Clear
Up Next and artists, as
[ticket 0067's findings](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/up-next-queue.md) recommend.

## What a person does

1. **Hold Select on a song, an album or an artist** while a song plays: Options opens, with Play Next, Play Last and
   Add to On-The-Go, Play Next highlighted. A song row is a row of any song list (Songs, an album's or an artist's
   songs, a playlist, a genre's or a composer's), an album row a row of Albums, and an artist row a row of Artists or
   of Album Artists. Options opens on another of Apple's list screens, so Menu gives Artists back on its row. The
   emulator test covers Songs, Albums, Artists and Album Artists; the other lists end in the same hook ([0067](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/up-next-queue.md#3-which-key-and-how-a-choice-reaches-extension-code)).
2. **Select** a row. Play Next puts the songs straight after the playing song, so the latest Play Next plays first;
   Play Last puts them at the end; an album keeps its track order, and an artist's songs go in the order the
   artist's songs list shows them. Add to On-The-Go is what holding Select does on
   stock. Options closes, and the list underneath is as it was, on the same row. The playing song plays on, and Now
   Playing's count grows, "1 of 23".
3. **Menu** closes Options and adds nothing.
4. **If an add fails**, because the queue would pass 60,000 songs, memory ran out, or On-The-Go is full, the row
   chosen reads Unavailable and Options stays open. Pixo Plus changes the title instead; setting the title again
   while the screen was up did not redraw it in the emulator, so the row says it.
5. **Up Next**, the last item in Music, lists the songs after the playing one by title, in the order they will play,
   however many there are. It is empty when nothing plays, and when On-The-Go itself plays. Select on a row does
   nothing.
6. **Hold Select on a row of Up Next**: Options opens with Clear Up Next. Choosing it asks Clear Up Next with Cancel
   and Clear, Cancel highlighted and first, as in Apple's own questions such as Reset All Settings. Clear removes
   every song after the playing one, and both answers go back to Up Next, which then has no rows after a Clear. The
   playing song plays to its end and playback stops there, as at the end of a list; Next on it does the same. Menu
   goes back a list and changes nothing. Play Next and Play Last then add to the emptied queue.

A playlist plays from a copy that Apple makes when a song is chosen, so Clear empties the copy and the saved
playlist keeps its songs. When On-The-Go plays, the queue is On-The-Go itself, so Up Next shows nothing and there is
nothing to clear: the saved playlist never changes.

Holding Select stays Apple's own add to On-The-Go when:

- nothing is playing, or the playing queue is On-The-Go itself;
- Shuffle is on: Apple then plays the queue in its shuffle order, where a copy would go last
  ([0067, open questions](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/up-next-queue.md#open-for-0075-to-settle)),
  and renumbering the order as Pixo Plus does is left for later;
- the queue plays in an order other than its list's, which the queues started from Songs and from an album in the
  test do not.

## How it works

| Piece | Where | Does |
| --- | --- | --- |
| `choices` | the core's [Options](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md#options), API 1.8, at `RAINBOS_OPTION_UP_NEXT` | Play Next, Play Last and Add to On-The-Go, each applying while there is a queue to add to, so that Options opens with them in place of Apple's add, which the core cancels; before API 1.8 this extension hooked `0xb1cd4` itself |
| `add` | Options' Play Next and Play Last | Checks the queue again and counts the songs (`0x4de7c` for an album), then calls Apple's own copy with the queue as the target instead of On-The-Go: `0x472f0` for a row, `0x48878` for the chosen album. They walk the browse list as Apple's add does, keep what it keeps, and hold the database around the copy |
| Order | `add` | Walks the browse list in `0x79418`'s order, as Apple's add does, except for an artist's row: that order there is 7, by artist, album and track, and the artist's songs list shows order 6, by album and track. In Album Artists an album artist's albums can have other artists (Various Artists), and order 7 would put them in by those artists, as Apple's add to On-The-Go still does, so `add` walks order 6 |
| `on_append` | `site_append`, `0x47ea4`, Apple's copy of one entry | During a Play Next only, gives each copy the position `{root, after}`: after the playing entry, then after the copy before it, so an album keeps its order. Otherwise it changes nothing |
| Add to On-The-Go | Options' third row | Calls `0xb1cd4` itself, which the core's hook lets through |
| `open_up_next` | the Up Next item, after Audiobooks in `Menu 0x25ee` | Counts the entries after the playing one by walking the queue's next links, remembering up to 32 of them evenly spaced on the way |
| `hold_up_next` | `(2, 0x6f)`, holding Select, bound while Up Next opens | Saves Music's own handler with `0x1b9e0`, which Menu back to Music restores, and binds the key to this function; it opens Options with Clear Up Next when Up Next is the list showing and has rows |
| `clear_up_next` | Clear | Removes each entry after the playing one with Apple's remove, `0x515e0`, holding the database. Apple's remove sends `'dpli'`, unlinks the entry from the queue and from its track's chain, takes it off the root's counts and drops the order caches, so the count, the caches and the next lookup stay Apple's own. The audio object keeps no pointer to the next entry (none in its first `0x3000` bytes, the preferences' `0x1000` or the manager's `0xc00`): the player looks it up when a song ends, so there is no prepared next track to reset |
| `up_next_text` | each row Apple draws | Walks to the row's entry from the nearer of the last row asked for and the remembered entry before it, by next links or previous links (`+0xc`), and gives the track's title from the title pool, `[track + 0x24]` in the database's `+0xb0`, as UTF-8 |

The queue counts its songs in a halfword and Apple's copy never checks it, so `add` refuses anything that would take
the queue past 60,000 songs, below the wrap at 65,536 and above the largest library a 4G holds in practice. Each
song added costs about 54 bytes of the queue's pool, and Apple rebuilds the queue's order caches, 12 bytes a song,
at the next lookup ([0067, memory](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/up-next-queue.md#4-how-the-queues-memory-grows)).

With the extension removed, holding Select adds to On-The-Go as on stock and Music has no Up Next: the core alone.

## Test

```sh
python3 up-next/test_up_next.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini, with 1.4.1's script IDs from its
`sdk/apple.ld`; the runs with Custom EQ and Gapless wait until those extensions list the mini, and are skipped until
then.

It needs what `core/test_e2e.py` needs, and rainbos-tools' testlib with `--seconds`. It takes about five minutes,
24 runs of rainbow-emu at once: 22 on 20 silent songs of 70 s, one on 600 songs of 1 s and one on 100 songs of
1 s with Album Artists. It checks:

- holding Select on a song opens Options;
- Play Next on Kelor Elvelven, Play Last on Lumros Mornes and Play Next on Ñois Faor, while Elwyn plays: Next then
  plays Ñois Faor, Kelor Elvelven and Fanesis Morlo, the song after Elwyn, each shown as Now Playing shows it when
  played from Songs, and the playing entry changes three times;
- Elwyn plays on through the adds: the playing entry never changes, Now Playing still shows Elwyn, and its count reads
  "1 of 23";
- Play Next on Kelor Elvelven, then Elwyn played to its end: Kelor Elvelven plays next;
- Up Next shows Ñois Faor, Kelor Elvelven, Fanesis Morlo and the rest, with Lumros Mornes last;
- with 598 songs to come, Up Next's last six rows are Songs' last six;
- Play Next on the album Müño Elsa: Up Next's first six rows are the album's six songs, in its order;
- holding Select with nothing playing changes nothing on screen, and Add to On-The-Go adds as Apple's hold does;
- with Shuffle set to Songs, holding Select does what it does without the extension;
- Play Next on the artist Yarfapa Dunpa: Up Next's first six rows are the artist's songs list's first six, and its
  last six Songs' last six; Play Last: Up Next's last six rows are the artist's songs list's last six;
- Menu from Options on an artist, and Play Next, give Artists back on the artist's row, with its title;
- Play Next on Various Artists in Album Artists: Up Next's first six rows are Various Artists' songs list's;
- Add to On-The-Go on an artist adds what Apple's hold adds on stock;
- holding Select on a row of Up Next opens Options with Clear Up Next, and its question has Cancel highlighted;
- Menu out of Options, Cancel, and Menu out of the question leave Up Next as it was, and add nothing to On-The-Go;
- Clear empties Up Next; then Elwyn plays to its end and playback stops, on the screen a list's last song ends on,
  and Next on Elwyn does what it does on a list's last song: no song starts and the playing entry is cleared;
- with Gapless on, Clear a second before Elwyn ends: the song that was next does not play;
- after a Clear, Play Next on Kelor Elvelven and Play Last on Lumros Mornes play in that order;
- while On-The-Go plays, Up Next is empty and a hold there opens nothing, and On-The-Go keeps its songs; after a
  Clear while the playlist Rainbow Test plays, the playlist keeps its songs;
- with Custom EQ loaded too, both extensions' lists open and work in one run;
- with the extension removed, the screens of a hold, of On-The-Go and of Now Playing are stock's.

Screens are compared below the title bar, whose battery icon changes as the emulator charges. Where a screen has no
reference in another run, the test holds the SHA-256 of one checked by eye.

Left alone for about 10 s while a song plays, the player goes to Now Playing, so the Gapless run turns the wheel
on the question until Clear is due.

The runs are on battery, so the core writes its reports. The songs fit Apple's read-ahead cache: in ticket 0075's
runs rainbow-emu never refilled it, so a song past what the cache read at play start stopped after its cached part
and the player skipped on; the 20 songs of 70 s at 128 kb/s, 22.4 MB, all fit in its 24.9 MB.

`UP_NEXT_WORK` moves the test's output from `build/up-next-test`.

On the 4G Color (ticket 0237), `test_up_next_color.py` runs eleven of those runs with 1.2.1's addresses on
rainbos-color's core and Up Next built for `ipod-4g-color`: queue, references, song-end, album, otg, cancel,
clear-end, list-end, artist-next, removed and stock. It checks the same things for them, comparing screens with each
other; Options, the edit Options, the question and an empty list are checked against hashes recorded from runs
checked by eye. On the Color, Up Next is Music's tenth row, after Audiobooks, and its lists use the core's list.c on
1.2.1's browse screens. `UP_NEXT_ONLY=queue,otg` runs only some runs, and `UP_NEXT_REUSE=1` checks the last runs
again without running them.

```sh
python3 up-next/test_up_next_color.py
```
