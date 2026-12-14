#!/usr/bin/env python3
"""End-to-end check of Up Next in rainbow-emu.

    python3 up-next/test_up_next.py

Builds the core, Up Next, Custom EQ and a firmware area with the core, and testlib disks of 20 silent songs of 70 s:
with Up Next, with Up Next and Custom EQ, and with no extension. Then it boots them in rainbow-emu at once, on
battery:

- queue: plays Elwyn from Songs, then holds Select on Kelor Elvelven and chooses Play Next, on Lumros Mornes and
  chooses Play Last, and on Ñois Faor and chooses Play Next. It opens Up Next, then Now Playing, and presses Next
  three times.
- references: plays Fanesis Morlo, Kelor Elvelven and Ñois Faor from Songs, for their Now Playing screens.
- song-end: plays Elwyn, chooses Play Next for Kelor Elvelven, and lets Elwyn play to its end.
- album: plays the first song of the album Junel Lobri from Albums, then holds Select on the next album, Müño Elsa,
  and chooses Play Next; opens the album and Up Next.
- otg: holds Select on Kelor Elvelven with nothing playing, then plays Léren, holds Select on Lumros Mornes and
  chooses Add to On-The-Go, and opens On-The-Go.
- shuffle: sets Shuffle to Songs, plays a song from Songs and holds Select on another.
- both: Custom EQ and Up Next: changes a band in Custom EQ's list, then plays Elwyn and chooses Play Next for Kelor
  Elvelven, and opens Up Next.
- cancel: plays Elwyn, holds Select on Up Next's first row, leaves Options with Menu, the question with Cancel and
  then with Menu twice, opens Up Next again, On-The-Go and Now Playing.
- clear-end, clear-next: plays Elwyn, opens Up Next and clears it, opens Up Next again and Now Playing, then lets
  Elwyn play to its end, or presses Next. list-end and list-end-next do the same from the last song of Songs, for
  what the player does at the end of a list.
- clear-gapless: turns Gapless on and clears Up Next a second before Elwyn ends, then lets it end.
- clear-add: clears Up Next, then chooses Play Next on Kelor Elvelven and Play Last on Lumros Mornes, opens Now
  Playing and presses Next three times.
- clear-otg: adds Kelor Elvelven and Lumros Mornes to On-The-Go, plays On-The-Go, holds Select in Up Next and opens
  On-The-Go again. clear-playlist: plays the playlist Rainbow Test, clears Up Next and opens the playlist again.
- artist and artist-stock: plays a song from Artists, holds Select on the artist and opens On-The-Go, with Up Next
  choosing Add to On-The-Go, and on Apple's firmware.
- artist-next: plays Elwyn, holds Select on the artist Yarfapa Dunpa in Artists, leaves Options with Menu, holds
  again and chooses Play Next; opens the artist's songs and Up Next. artist-last: the same with Play Last.
- album-artist: on a disk of 100 songs of 1 s with Album Artists too, plays the first song and pauses it, holds
  Select on Various Artists in Album Artists and chooses Play Next; opens its songs and Up Next.
- long: a disk of 600 songs of 1 s. Plays the first song from Songs and pauses it, scrolls Songs and Up Next to
  their ends.
- removed and stock: the disk without the extension, on the core and on Apple's firmware: plays Elwyn, holds Select
  on Kelor Elvelven and opens On-The-Go.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/up-next-test, or $UP_NEXT_WORK. RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py); there the
both and clear-gapless runs wait until Custom EQ and Gapless list the mini, and are skipped until then.
"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, MODEL, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
from emu_model import EMU_ARGS, NEEDS, SCREEN, build_area  # noqa: E402

WORK = Path(os.environ.get("UP_NEXT_WORK", ROOT / "build/up-next-test"))
# rainbow-emu plays only what Apple's read-ahead cache holds, about 24.9 MB read when a song starts, and never
# refills it. 20 songs of 70 s at 128 kb/s, 22.4 MB, all fit, and the first song plays on through every add.
TRACKS = 20
SECONDS = 70
# More songs to come than the 500 rows Up Next once stopped at.
LONG_TRACKS = 600
# Enough songs for an album artist, Various Artists, that is no song's artist.
ALBUM_ARTIST_TRACKS = 100
# Each model's screen: below the title bar, whose battery icon moves while it charges; the title bar left of the
# battery icon; Now Playing's title, artist and album lines (the mini's has no album line) and its "1 of 20"; and a
# list's rows, from the top of the first, their height, how many show, and the columns left of arrows and scroll
# bar. Then where the audio object stores a new playing entry at + 0x2a8, once each time another song starts
# (0xa9424 and 0xa96b8 clear it just before on the 4G mono), and where it clears the playing entry, before each new
# one and when playback stops.
MODELS = {
    "ipod-4g-mono": dict(body=range(20, 128), title_columns=128, track=range(39, 87), position=range(23, 33),
                         rows=(20, 18, 6, range(0, 120)), store=0xA9210, clear=0xA9424),
    "ipod-mini-2g": dict(body=range(20, 110), title_columns=105, track=range(39, 75), position=range(23, 33),
                         rows=(20, 18, 5, range(0, 115)), store=0xA34E8, clear=0xA36FC),
    # The 4G Color's suite is test_up_next_color.py, which runs these scripts with this shape (ticket 0237).
    "ipod-4g-color": dict(body=range(22, 176), title_columns=180, track=range(50, 125), position=range(28, 45),
                          rows=(22, 22, 7, range(0, 190)), store=0xC2CE8, clear=0xC2EFC),
}
SHAPE = MODELS[MODEL]
BODY = SHAPE["body"]
TITLE_COLUMNS = SHAPE["title_columns"]
NOW_PLAYING_TRACK = SHAPE["track"]
NOW_PLAYING_POSITION = SHAPE["position"]
ROW_TOP, ROW_HEIGHT, ROWS, ROW_COLUMNS = SHAPE["rows"]
PLAYING_STORE = SHAPE["store"]
PLAYING_CLEAR = SHAPE["clear"]

# Choose English and spend the wheel's first four positions, which move nothing; from then on every five positions
# move a list one row. The main menu has Music highlighted.
BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
# After a song starts, Apple reads ahead through the next songs' files before the interface takes input again.
SETTLE = "wait 10s\n"
# The wheel ignores its first four positions after boot, and again at some screen changes, which these spend. Where
# it does is from runs checked by eye: after Options closes, and after some returns from Now Playing.
DEAD = "turn 4\nwait 300ms\n"
# Options' rows. Each closes Options.
PLAY_NEXT = OPEN + DEAD
PLAY_LAST = "turn 5\nwait 300ms\n" + OPEN + DEAD
ADD_TO_OTG = "turn 10\nwait 300ms\n" + OPEN + DEAD
LAST = "turn 200\nwait 1s\n"


def down(rows):
    """Moves the highlight of a list or menu down. Each list keeps its highlight, and a list opened from its parent
    starts at its top. The scripts move only down, and up only to the top: in rainbow-emu a turn up after Now Playing
    can be lost."""
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


TOP = "turn -100\nwait 1s\n"
# Songs, in Songs' order: Elwyn, Fanesis Morlo, Junfa, Kelor Elvelven, Léren, Lumros Mornes, Müorlo, Ñois Faor.
ELWYN, FANESIS, KELOR, LEREN, LUMROS, NOIS = 0, 1, 3, 4, 5, 7
# Rows of the main menu, Music, Settings and Albums.
SETTINGS = 2
SONGS, ALBUMS = 3, 2
SHUFFLE_ROW, CUSTOM_EQ = 2, 7
JUNEL_LOBRI, MUNO_ELSA = 1, 2
# From the main menu, with Music highlighted: Music, Songs, and Elwyn, which opens Now Playing; then back to Songs,
# with Elwyn highlighted.
PLAY_ELWYN = OPEN + down(SONGS) + OPEN + OPEN + "screenshot np-start.png\n" + SETTLE + BACK
# From a list in Music: Music, and its last item, Up Next.
UP_NEXT = BACK + LAST + OPEN
# From a list in Music: the main menu, and its last item, Now Playing.
NOW_PLAYING = BACK + BACK + LAST + OPEN
PROBES = f"probe-at {PLAYING_STORE:#x} heap\nprobe-at {PLAYING_CLEAR:#x} heap\n"

QUEUE = (PROBES + BOOT + PLAY_ELWYN + "log adds\n"
         + down(KELOR) + HOLD + "screenshot options.png\n" + PLAY_NEXT + "screenshot closed.png\n"
         + down(LUMROS - KELOR) + HOLD + PLAY_LAST
         + down(NOIS - LUMROS) + HOLD + PLAY_NEXT
         + UP_NEXT + "screenshot up-next.png\n" + LAST + "screenshot up-next-end.png\n"
         + NOW_PLAYING + "screenshot np-after.png\nlog next\n"
         + "".join(f"press next\n{SETTLE}screenshot np-next{i}.png\n" for i in (1, 2, 3)) + "log end\n")
# Play Next on Kelor Elvelven, then Elwyn plays to its end.
SONG_END = (PROBES + BOOT + PLAY_ELWYN + down(KELOR) + HOLD + PLAY_NEXT + NOW_PLAYING + "log next\n"
            + f"wait {SECONDS}s\nscreenshot np-end.png\nlog end\n")
# Each song played from Songs, for its Now Playing screen.
REFERENCES = (BOOT + OPEN + down(SONGS) + OPEN
              + "".join(down(n - m) + OPEN + SETTLE + f"screenshot ref{n}.png\n" + BACK + DEAD
                        for m, n in ((0, FANESIS), (FANESIS, KELOR), (KELOR, LUMROS), (LUMROS, NOIS))))
# Plays the first song of Junel Lobri, then holds Select on the next album, Müño Elsa.
ALBUM = (BOOT + OPEN + down(ALBUMS) + OPEN + down(JUNEL_LOBRI) + OPEN + OPEN + SETTLE + BACK + BACK + DEAD
         + down(MUNO_ELSA - JUNEL_LOBRI) + HOLD + PLAY_NEXT + "screenshot albums.png\n" + OPEN
         + "screenshot album.png\n" + BACK + UP_NEXT + "screenshot up-next.png\n")
# Holds Select on Kelor Elvelven with nothing playing, then plays Léren and adds Lumros Mornes to On-The-Go.
OTG = (BOOT + OPEN + down(SONGS) + OPEN + down(KELOR) + "screenshot idle-before.png\n" + HOLD
       + "screenshot idle-held.png\n" + down(LEREN - KELOR) + OPEN + SETTLE + BACK + DEAD + down(LUMROS - LEREN) + HOLD
       + ADD_TO_OTG + "screenshot closed.png\n" + BACK + TOP + OPEN + "screenshot playlists.png\n" + LAST + OPEN
       + "screenshot otg.png\n")
# In Up Next: Options, Clear Up Next, and the question with Cancel highlighted. CLEAR moves to Clear, the last row,
# past any positions the wheel ignores, and chooses it.
QUESTION = HOLD + OPEN
CLEAR = "turn 10\nwait 500ms\n" + OPEN
# Plays Elwyn and holds Select in Up Next; Menu out of Options; Cancel; Menu out of the question and of Options. Then
# Up Next again, and On-The-Go.
CANCEL = (BOOT + PLAY_ELWYN + UP_NEXT + "screenshot up-next.png\n" + HOLD + "screenshot held.png\n" + BACK
          + "screenshot after-menu.png\n" + QUESTION + "screenshot question.png\n" + OPEN
          + "screenshot after-cancel.png\n" + QUESTION + BACK + BACK + "screenshot after-question-menu.png\n" + UP_NEXT
          + "screenshot reopened.png\n" + BACK + TOP + OPEN + LAST + OPEN + "screenshot otg.png\n")
# Plays Elwyn and clears Up Next, then opens it again and Now Playing.
CLEARED = (PROBES + BOOT + PLAY_ELWYN + UP_NEXT + QUESTION + CLEAR + "screenshot cleared.png\n" + UP_NEXT
           + "screenshot reopened.png\n" + NOW_PLAYING + "log cleared\n")
# The last song of Songs, and Now Playing.
LAST_SONG = (PROBES + BOOT + OPEN + down(SONGS) + OPEN + down(TRACKS - 1) + OPEN + SETTLE + BACK + NOW_PLAYING
             + "log cleared\n")
TO_SONG_END = f"wait {SECONDS}s\nscreenshot end.png\nlog end\n"
NEXT_AT_END = "press next\nwait 5s\nscreenshot end.png\nlog end\n"
# Gapless on, in Settings' fifth row after Repeat; then Clear a second before Elwyn ends, at 94 s, when Gapless has
# its 20 ms tick: Elwyn starts at 25.0 s, and Clear is highlighted at 51.5 s. Left alone that long, the player goes to
# Now Playing within 10 s, so the wheel turns down every 2.35 s, which leaves Clear, the last row, highlighted.
KEEP_AWAKE = "wait 2s\nturn 5\nwait 300ms\n"
GAPLESS_ROW = 4
CLEAR_GAPLESS = (PROBES + BOOT + down(SETTINGS) + OPEN + down(GAPLESS_ROW) + "press select\nwait 1s\n"
                 + "screenshot gapless.png\n" + BACK + TOP + PLAY_ELWYN + UP_NEXT + QUESTION + "turn 10\nwait 500ms\n"
                 + "log question\n" + KEEP_AWAKE * 18 + "wait 70ms\nlog clearing\n" + OPEN + "log cleared\n"
                 + TO_SONG_END)
# Clears Up Next, then Play Next on Kelor Elvelven and Play Last on Lumros Mornes from Songs, and Next three times.
# The wheel ignores four positions after Clear and in the second Options, checked by eye.
CLEAR_ADD = (PROBES + BOOT + PLAY_ELWYN + UP_NEXT + QUESTION + CLEAR + BACK + TOP + DEAD + down(SONGS) + OPEN
             + down(KELOR) + HOLD + PLAY_NEXT + down(LUMROS - KELOR) + HOLD + DEAD + PLAY_LAST + NOW_PLAYING
             + "log next\n"
             + "".join(f"press next\n{SETTLE}screenshot np-next{i}.png\n" for i in (1, 2, 3)) + "log end\n")
# Adds Kelor Elvelven and Lumros Mornes to On-The-Go and plays it; Up Next, a hold there, and On-The-Go again. The
# screens of a list playing show the playing song's speaker.
CLEAR_OTG = (BOOT + PLAY_ELWYN + down(KELOR) + HOLD + ADD_TO_OTG + down(LUMROS - KELOR) + HOLD + ADD_TO_OTG + BACK + TOP
             + OPEN + LAST + OPEN + OPEN + SETTLE + BACK + "screenshot otg-before.png\n" + BACK + UP_NEXT
             + "screenshot up-next.png\n" + HOLD + "screenshot held.png\n" + BACK + TOP + OPEN + LAST + OPEN
             + "screenshot otg-after.png\n")
# Plays the first song of the playlist Rainbow Test, clears Up Next, and opens the playlist again.
CLEAR_PLAYLIST = (BOOT + OPEN + OPEN + OPEN + OPEN + SETTLE + BACK + "screenshot playlist-before.png\n" + BACK
                  + UP_NEXT + "screenshot up-next.png\n" + QUESTION + CLEAR + "screenshot cleared.png\n" + BACK + TOP
                  + OPEN + OPEN + "screenshot playlist-after.png\n")
# One Select on Shuffle sets it to Songs.
SHUFFLE = (BOOT + down(SETTINGS) + OPEN + down(SHUFFLE_ROW) + "press select\nwait 1s\nscreenshot shuffle-songs.png\n"
           + BACK + TOP + PLAY_ELWYN + down(KELOR) + "screenshot before.png\n" + HOLD + "screenshot held.png\n")
# Select on a band raises it by 3 dB. Then Music, and Play Next.
BOTH = (BOOT + down(SETTINGS) + OPEN + down(CUSTOM_EQ) + OPEN + "screenshot eq.png\npress select\nwait 1s\n"
        "screenshot eq-set.png\n" + BACK + BACK + TOP + PLAY_ELWYN + down(KELOR) + HOLD + "screenshot options.png\n"
        + PLAY_NEXT + UP_NEXT + "screenshot up-next.png\n")
# Plays the first song of the artist from Artists, then holds Select on the artist, and opens On-The-Go.
ARTIST = (BOOT + OPEN + down(1) + OPEN + down(1) + OPEN + OPEN + OPEN + SETTLE + BACK + BACK + BACK + HOLD
          + "screenshot held.png\n" + BACK + TOP + OPEN + LAST + OPEN + "screenshot otg.png\n")
# From Songs: Music, Artists, and the one artist, Yarfapa Dunpa, below All.
ARTISTS, YARFAPA = 1, 1
TO_ARTIST = BACK + TOP + DEAD + down(ARTISTS) + OPEN + down(YARFAPA)
# From an artist's row: its albums, and All, its songs.
ARTIST_SONGS = OPEN + OPEN
ARTIST_NEXT = (BOOT + PLAY_ELWYN + LAST + "screenshot songs-end.png\n" + TO_ARTIST + "screenshot artists.png\n" + HOLD
               + "screenshot options.png\n" + BACK + "screenshot menu.png\n" + HOLD + PLAY_NEXT
               + "screenshot closed.png\n" + ARTIST_SONGS + "screenshot artist-songs.png\n" + BACK + BACK + UP_NEXT
               + "screenshot up-next.png\n" + LAST + "screenshot up-next-end.png\n")
ARTIST_LAST = (BOOT + PLAY_ELWYN + TO_ARTIST + HOLD + PLAY_LAST + ARTIST_SONGS + LAST
               + "screenshot artist-songs-end.png\n" + BACK + BACK + UP_NEXT + LAST + "screenshot up-next-end.png\n")
ARTIST_OTG = ARTIST.replace("screenshot held.png\n", "screenshot held.png\n" + ADD_TO_OTG)
# Music with Album Artists: Album Artists third, and Songs one row lower. Various Artists is Album Artists' fifth row.
ALBUM_ARTISTS, VARIOUS_ARTISTS = 2, 4
ALBUM_ARTIST = (BOOT + OPEN + down(SONGS + 1) + OPEN + OPEN + "press play\n" + SETTLE + BACK + BACK + TOP + DEAD
                + down(ALBUM_ARTISTS) + OPEN + down(VARIOUS_ARTISTS) + "screenshot album-artists.png\n" + HOLD
                + PLAY_NEXT + "screenshot closed.png\n" + ARTIST_SONGS + "screenshot songs.png\n" + BACK + BACK
                + UP_NEXT + "screenshot up-next.png\n")
# Plays the first song of 600 from Songs and pauses it, then the ends of Songs and of Up Next.
TO_END = "turn 3100\nwait 5s\n"
LONG = (BOOT + OPEN + down(SONGS) + OPEN + OPEN + "press play\n" + SETTLE + BACK + TO_END + "screenshot songs-end.png\n"
        + UP_NEXT + TO_END + "screenshot up-next-end.png\n")
WITHOUT = (BOOT + PLAY_ELWYN + down(KELOR) + "screenshot before.png\n" + HOLD + "screenshot held.png\n" + BACK + TOP
           + OPEN + LAST + OPEN + "screenshot otg.png\n" + BACK + NOW_PLAYING + "screenshot np-after.png\n")

# SHA-256 of the screens below the title bar, recorded from runs whose screenshots were checked by eye: Options with
# Play Next highlighted; Up Next after the three adds, from Ñois Faor, and at its end, Lumros Mornes; Up Next after
# Play Next on Müño Elsa, from Fanesis Morlo; On-The-Go with Kelor Elvelven and Lumros Mornes; Custom EQ's bands at
# 0 dB, and with 60 Hz at +3 dB; Up Next after Play Next on Kelor Elvelven with Custom EQ loaded; On-The-Go empty,
# with Apple's hint; Options from a hold in Up Next, with Clear Up Next; the question, Cancel highlighted over Clear;
# a list with no rows; and On-The-Go on Apple's firmware after a hold on Kelor Elvelven.
HASHES = {
    "ipod-4g-mono": {
        "OPTIONS_SCREEN": "06eba5591f0c43c845930ceb9d31207185697218b38c591ae114d8626fb5b46d",
        "UP_NEXT_SCREEN": "0fed14a476fcca420bf8f06b89f5923bbd050e5cc9aaedf101d5809e986fe770",
        "UP_NEXT_END_SCREEN": "1ead2ee35073d5899aae6af2e8f92a2b71ebb786f08477361a35b0f170c3fc6b",
        "ALBUM_UP_NEXT_SCREEN": "b535fb4541306975fae551964792e4d8800097b295f7832c9800043f0e25266c",
        "OTG_SCREEN": "f58494dec4bf42424468e557fc8b98947de51f4953cd7eced5333ee6f0c2045e",
        "EQ_SCREEN": "848abf5db678c631a4ab9641f7e9aa8bcdcd1b052f8655cea368d118f464736b",
        "EQ_SET_SCREEN": "a95565ed8dba10c74a09e3d7c709a103fe3a2b92dd72151bfd634e93785275d9",
        "BOTH_UP_NEXT_SCREEN": "8c4cd9f021e914cc9bfbd69ad0e7e98227da4a164360ac88054be435e039f393",
        "EMPTY_OTG_SCREEN": "37dc856d53b8a31ecaa552cde2e18af0fcccb40d14f2c1c2c341d234cf1d9030",
        "EDIT_OPTIONS_SCREEN": "0eca49503058cb7cb9963d4a1f9577242658bac1fe1d47563101e0f95d88f87c",
        "QUESTION_SCREEN": "250938bb81d0b9f755cc1380ca159def3e9ee85b14ca99d2d84f881d4805a53c",
        "EMPTY_LIST_SCREEN": "1a444bc64681053901afee9284b0a9f0958a9a81109ce11dbcfc107819fb6967",
        "STOCK_OTG_SCREEN": "115b309ce2388c3334219e10993cbd72463f0b9433b7c1bc2435e77765b80cdb",
    },
    "ipod-mini-2g": {
        "OPTIONS_SCREEN": "5b6b00714b726dba3574a6b9eb55c681d04f1753084393730ed6502d62a1186c",
        "UP_NEXT_SCREEN": "3a74521aae0ee92d345afa00baef61140e9aa1c01ac216d9f3f527bba4a26ab5",
        "UP_NEXT_END_SCREEN": "0d316944c06102593bda3587fbc351fdc1f39e203aa420b3bcceed989b66a95b",
        "ALBUM_UP_NEXT_SCREEN": "fbbe7d5b775c4675a52d82f6b7a3f708483cc1ccd8292ef30821a45747200396",
        "OTG_SCREEN": "e26af21c114522aa4c2717c208116d9523135b7548d08a2ae6b321bbc2810939",
        # Recorded once Custom EQ lists the mini 2G (ticket 0230); until then its run is skipped.
        "EQ_SCREEN": "",
        "EQ_SET_SCREEN": "",
        "BOTH_UP_NEXT_SCREEN": "",
        "EMPTY_OTG_SCREEN": "cc7e506985c86a5fba4f5140018d4e0b2102f061787bf7dab1956bb953594e16",
        "EDIT_OPTIONS_SCREEN": "5fbf929d32fe9ecd6e3f2b3dc3f61a166e79fff59647bb4890aaa1836b806177",
        "QUESTION_SCREEN": "b3a6949bcea83e3f27615cc3cffb19bcd6cf4bec5dd772257fe18f3b5c4e94d1",
        "EMPTY_LIST_SCREEN": "4d09d4e61b0d67f52aef3132ab1cc91a84ff3d3c9fe9ce0752ad18c9f6028cf6",
        "STOCK_OTG_SCREEN": "03ebb0bf827efe4b3c72e73ded266f3c71ffe8ffee44502d1f94403a72695513",
    },
    # The 4G Color's suite, test_up_next_color.py, checks these four and compares the other screens between runs.
    "ipod-4g-color": dict.fromkeys(("UP_NEXT_SCREEN", "UP_NEXT_END_SCREEN", "ALBUM_UP_NEXT_SCREEN", "OTG_SCREEN",
                                    "EQ_SCREEN", "EQ_SET_SCREEN", "BOTH_UP_NEXT_SCREEN", "EMPTY_OTG_SCREEN",
                                    "STOCK_OTG_SCREEN"), "") | {
        "OPTIONS_SCREEN": "f3ee809ab86ce84a375655aaae1f7f4e72204cdf707e8e73746075eecbd6d889",
        "EDIT_OPTIONS_SCREEN": "134c1f5a0dcdcaa3a35d5ad06876dd8f1db5595fc4e62004a029320af4eef787",
        "QUESTION_SCREEN": "0ba07e68927f15d30c71ce94c98ce972d420cb7235ca624df978dc05dd0af4f8",
        "EMPTY_LIST_SCREEN": "5fd513a5489728b31fa7df9a32cbf020dec64759000a0859486f426512018935",
    },
}[MODEL]
OPTIONS_SCREEN = HASHES["OPTIONS_SCREEN"]
UP_NEXT_SCREEN = HASHES["UP_NEXT_SCREEN"]
UP_NEXT_END_SCREEN = HASHES["UP_NEXT_END_SCREEN"]
ALBUM_UP_NEXT_SCREEN = HASHES["ALBUM_UP_NEXT_SCREEN"]
OTG_SCREEN = HASHES["OTG_SCREEN"]
EQ_SCREEN = HASHES["EQ_SCREEN"]
EQ_SET_SCREEN = HASHES["EQ_SET_SCREEN"]
BOTH_UP_NEXT_SCREEN = HASHES["BOTH_UP_NEXT_SCREEN"]
EMPTY_OTG_SCREEN = HASHES["EMPTY_OTG_SCREEN"]
EDIT_OPTIONS_SCREEN = HASHES["EDIT_OPTIONS_SCREEN"]
QUESTION_SCREEN = HASHES["QUESTION_SCREEN"]
EMPTY_LIST_SCREEN = HASHES["EMPTY_LIST_SCREEN"]
STOCK_OTG_SCREEN = HASHES["STOCK_OTG_SCREEN"]


# The other extensions two runs use, each with whether it lists this model.
OTHERS = {n: MODEL in json.loads((HERE.parent / n / "extension.json").read_text())["models"]
          for n in ("custom-eq", "gapless")}


def list_row(png, n, columns=ROW_COLUMNS):
    """The pixels of row n of a list screen, ROWS rows of ROW_HEIGHT pixels under the title bar, left of arrows and
    scroll bar."""
    pixels = png_pixels(png)
    top = ROW_TOP + ROW_HEIGHT * n
    return b"".join(bytes(pixels[y][x] for x in columns) for y in range(top, top + ROW_HEIGHT))


class UpNextInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        area = build_area(WORK)
        for ext in (HERE, HERE.parent / "album-artists", *(HERE.parent / n for n in OTHERS if OTHERS[n])):
            run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, ext)
        disks = {"up-next": ("up-next",), "none": ()}
        if OTHERS["custom-eq"]:
            disks["both"] = ("up-next", "custom-eq")
        for disk, names in disks.items():
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS,
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{disk}.img")
        if OTHERS["gapless"]:
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS,
                *(a for n in ("up-next", "gapless") for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / "disk-gapless.img")
        run(TESTLIB, "--tracks", ALBUM_ARTIST_TRACKS, "--audio",
            *(a for n in ("up-next", "album-artists") for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
            "--out", WORK / "disk-album-artists.img")
        run(TESTLIB, "--tracks", LONG_TRACKS, "--audio", "--add", f"RainbOS/ext/up-next.rbx={WORK / 'up-next'}.rbx",
            "--out", WORK / "disk-long.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), *EMU_ARGS, "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"),
                 "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"queue": (QUEUE, "up-next", area), "song-end": (SONG_END, "up-next", area),
                "references": (REFERENCES, "up-next", area), "album": (ALBUM, "up-next", area),
                "otg": (OTG, "up-next", area), "shuffle": (SHUFFLE, "up-next", area), "both": (BOTH, "both", area),
                "removed": (WITHOUT, "none", area), "stock": (WITHOUT, "none", STOCK),
                "cancel": (CANCEL, "up-next", area), "artist": (ARTIST_OTG, "up-next", area),
                "artist-stock": (ARTIST, "none", STOCK),
                "long": (LONG, "long", area), "artist-next": (ARTIST_NEXT, "up-next", area),
                "artist-last": (ARTIST_LAST, "up-next", area),
                "album-artist": (ALBUM_ARTIST, "album-artists", area), "clear-end": (CLEARED + TO_SONG_END, "up-next", area),
                "clear-next": (CLEARED + NEXT_AT_END, "up-next", area),
                "list-end": (LAST_SONG + TO_SONG_END, "up-next", area),
                "list-end-next": (LAST_SONG + NEXT_AT_END, "up-next", area),
                "clear-gapless": (CLEAR_GAPLESS, "gapless", area), "clear-add": (CLEAR_ADD, "up-next", area),
                "clear-otg": (CLEAR_OTG, "up-next", area), "clear-playlist": (CLEAR_PLAYLIST, "up-next", area)}
        needs = {"both": "custom-eq", "gapless": "gapless"}
        runs = {name: args for name, args in runs.items() if OTHERS.get(needs.get(args[1]), True)}
        procs = {name: start(name, *args) for name, args in runs.items()}
        cls.logs = {}
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def shot(self, name, shot):
        return (WORK / name / shot).read_bytes()

    def screen(self, name, shot, rows=BODY):
        return screen_rows(self.shot(name, shot), rows)

    def songs_started(self, name, after, before, at=PLAYING_STORE):
        """How many times the playing entry changed between two log lines of a run."""
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return log.count(f"CPU at {at:#010x}")

    def assert_stopped(self, name, after="cleared"):
        """Between the log lines after and end, no song started and playback stopped."""
        self.assertEqual(self.songs_started(name, after, "end"), 0)
        self.assertEqual(self.songs_started(name, after, "end", PLAYING_CLEAR), 1)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_holding_select_on_a_song_opens_options(self):
        self.assertEqual(self.screen("queue", "options.png"), OPTIONS_SCREEN)

    def test_play_next_and_play_last_play_in_that_order(self):
        # Ñois Faor, the last Play Next, then Kelor Elvelven, then the song after Elwyn in Songs.
        for i, ref in ((1, NOIS), (2, KELOR), (3, FANESIS)):
            with self.subTest(next=i):
                self.assertEqual(self.screen("queue", f"np-next{i}.png", NOW_PLAYING_TRACK),
                                 self.screen("references", f"ref{ref}.png", NOW_PLAYING_TRACK))
        self.assertEqual(self.songs_started("queue", "next", "end"), 3)

    def test_a_song_played_next_plays_when_the_song_before_it_ends(self):
        self.assertEqual(self.songs_started("song-end", "next", "end"), 1)
        self.assertEqual(self.screen("song-end", "np-end.png", NOW_PLAYING_TRACK),
                         self.screen("references", f"ref{KELOR}.png", NOW_PLAYING_TRACK))

    def test_the_playing_song_keeps_playing_while_songs_are_added(self):
        self.assertEqual(self.songs_started("queue", "adds", "next"), 0)
        self.assertEqual(self.screen("queue", "np-after.png", NOW_PLAYING_TRACK),
                         self.screen("queue", "np-start.png", NOW_PLAYING_TRACK))
        # "1 of 23" now, not "1 of 20".
        self.assertNotEqual(self.screen("queue", "np-after.png", NOW_PLAYING_POSITION),
                            self.screen("queue", "np-start.png", NOW_PLAYING_POSITION))

    def test_up_next_lists_the_songs_to_come_with_play_last_last(self):
        self.assertEqual(self.screen("queue", "up-next.png"), UP_NEXT_SCREEN)
        self.assertEqual(self.screen("queue", "up-next-end.png"), UP_NEXT_END_SCREEN)

    def test_up_next_lists_every_song_to_come_past_500(self):
        # Songs' last rows are the queue's last songs, in play order.
        songs, up_next = self.shot("long", "songs-end.png"), self.shot("long", "up-next-end.png")
        for n in range(ROWS):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))

    def test_play_next_on_an_album_puts_its_songs_next_in_order(self):
        album, up_next = self.shot("album", "album.png"), self.shot("album", "up-next.png")
        for n in range(ROWS):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(album, n))
        self.assertEqual(self.screen("album", "up-next.png"), ALBUM_UP_NEXT_SCREEN)

    def test_add_to_on_the_go_and_holding_with_nothing_playing_are_apples_add(self):
        self.assertEqual(self.screen("otg", "idle-held.png"), self.screen("otg", "idle-before.png"))
        self.assertEqual(self.screen("otg", "otg.png"), OTG_SCREEN)

    def test_while_shuffled_holding_select_stays_apples(self):
        self.assertEqual(self.screen("shuffle", "held.png"), self.screen("shuffle", "before.png"))

    def test_holding_select_in_up_next_opens_options_with_clear_up_next(self):
        self.assertEqual(self.screen("cancel", "held.png"), EDIT_OPTIONS_SCREEN)
        self.assertEqual(self.screen("cancel", "question.png"), QUESTION_SCREEN)

    def test_cancel_and_menu_leave_the_queue_as_it_was(self):
        up_next = self.screen("cancel", "up-next.png")
        for shot in ("after-menu.png", "after-cancel.png", "after-question-menu.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("cancel", shot), up_next)
        self.assertEqual(self.screen("cancel", "otg.png"), EMPTY_OTG_SCREEN)

    def test_clear_empties_up_next_and_playback_stops_at_the_end_of_the_song(self):
        for shot in ("cleared.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("clear-end", shot), EMPTY_LIST_SCREEN)
        for name in ("clear-end", "list-end", "clear-next", "list-end-next"):
            with self.subTest(name):
                self.assert_stopped(name)
        self.assertEqual(self.screen("clear-end", "end.png"), self.screen("list-end", "end.png"))

    def test_next_after_clear_does_what_it_does_at_the_end_of_a_list(self):
        self.assertEqual(self.screen("clear-next", "end.png"), self.screen("list-end-next", "end.png"))

    def test_with_gapless_the_song_that_was_next_does_not_play_after_clear(self):
        if not OTHERS["gapless"]:
            self.skipTest(f"Gapless does not list {MODEL}")
        # Elwyn ends a second after the press on Clear.
        self.assert_stopped("clear-gapless", "clearing")
        # Up Next, still showing, has no rows.
        self.assertEqual(self.screen("clear-gapless", "end.png"), EMPTY_LIST_SCREEN)

    def test_play_next_and_play_last_after_clear_add_to_the_empty_queue(self):
        for i, ref in ((1, KELOR), (2, LUMROS)):
            with self.subTest(next=i):
                self.assertEqual(self.screen("clear-add", f"np-next{i}.png", NOW_PLAYING_TRACK),
                                 self.screen("references", f"ref{ref}.png", NOW_PLAYING_TRACK))
        self.assertEqual(self.songs_started("clear-add", "next", "end"), 2)

    def test_clear_leaves_saved_playlists_unchanged(self):
        # On-The-Go playing is the queue itself: Up Next is empty, and holding Select there opens nothing.
        self.assertEqual(self.screen("clear-otg", "up-next.png"), EMPTY_LIST_SCREEN)
        self.assertEqual(self.screen("clear-otg", "held.png"), EMPTY_LIST_SCREEN)
        self.assertEqual(self.screen("clear-otg", "otg-after.png"), self.screen("clear-otg", "otg-before.png"))
        # A playlist plays from a copy, which Clear empties.
        self.assertEqual(self.screen("clear-playlist", "cleared.png"), EMPTY_LIST_SCREEN)
        self.assertNotEqual(self.screen("clear-playlist", "up-next.png"), EMPTY_LIST_SCREEN)
        self.assertEqual(self.screen("clear-playlist", "playlist-after.png"),
                         self.screen("clear-playlist", "playlist-before.png"))

    def titled(self, name, shot):
        """A screen with its title, left of the battery icon."""
        pixels = png_pixels(self.shot(name, shot))
        return [pixels[y][:TITLE_COLUMNS] for y in range(BODY.start)] + [pixels[y] for y in BODY]

    def test_play_next_on_an_artist_puts_its_songs_next_in_order(self):
        songs, up_next = self.shot("artist-next", "artist-songs.png"), self.shot("artist-next", "up-next.png")
        for n in range(ROWS):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))
        # The queue's own songs come after them, ending as Songs ends.
        songs, up_next = self.shot("artist-next", "songs-end.png"), self.shot("artist-next", "up-next-end.png")
        for n in range(ROWS):
            with self.subTest(end_row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))

    def test_play_last_on_an_artist_puts_its_songs_last_in_order(self):
        songs, up_next = self.shot("artist-last", "artist-songs-end.png"), self.shot("artist-last", "up-next-end.png")
        for n in range(ROWS):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))

    def test_options_on_an_artist_goes_back_to_artists_on_its_row(self):
        artists = self.titled("artist-next", "artists.png")
        self.assertEqual(self.screen("artist-next", "options.png"), OPTIONS_SCREEN)
        for shot in ("menu.png", "closed.png"):
            with self.subTest(shot):
                self.assertEqual(self.titled("artist-next", shot), artists)

    def test_play_next_on_an_album_artist_adds_what_album_artists_shows(self):
        songs, up_next = self.shot("album-artist", "songs.png"), self.shot("album-artist", "up-next.png")
        # Various Artists' albums have other artists, so the songs go in by album, as the list shows them, not by
        # artist as Apple's add to On-The-Go puts them.
        for n in range(ROWS):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))
        self.assertEqual(self.titled("album-artist", "closed.png"), self.titled("album-artist", "album-artists.png"))

    def test_add_to_on_the_go_on_an_artist_adds_what_apples_hold_adds(self):
        self.assertEqual(self.screen("artist", "held.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("artist", "otg.png"), self.screen("artist-stock", "otg.png"))

    def test_custom_eq_and_up_next_lists_work_together(self):
        if not OTHERS["custom-eq"]:
            self.skipTest(f"Custom EQ does not list {MODEL}")
        self.assertEqual(self.screen("both", "eq.png"), EQ_SCREEN)
        self.assertEqual(self.screen("both", "eq-set.png"), EQ_SET_SCREEN)
        self.assertEqual(self.screen("both", "options.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("both", "up-next.png"), BOTH_UP_NEXT_SCREEN)

    def test_with_the_extension_removed_the_player_is_stock(self):
        for shot in ("before.png", "held.png", "otg.png", "np-after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("removed", shot), self.screen("stock", shot))
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))
        self.assertEqual(self.screen("stock", "otg.png"), STOCK_OTG_SCREEN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
