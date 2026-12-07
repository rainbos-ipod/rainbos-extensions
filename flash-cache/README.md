# Flash Cache

On a player whose disk is flash, the music read-ahead cache asks for 32 blocks of 256 KiB, 8 MiB, instead of
Apple's 128, and leaves about 16 MB more heap for large libraries and long lists. A hard disk keeps Apple's cache,
which lets the drive spin down between reads. Ticket
[0131](../../../rainbow-ipod-installer/issues/features/0131-the-smaller-flash-cache-as-an-extension-in-the-emulator.md),
on the findings of tickets
[0037](../../../rainbow-ipod-installer/issues/initial-research/0037-the-first-memory-fix-chosen-from-the-heap-report.md)
and
[0057](../../../rainbow-ipod-installer/issues/initial-research/0057-why-the-player-restarts-on-some-tracks-with-a-smaller-read-ahead-cache.md).

## How it works

`0x31c9c` sizes the cache just after the import, asking `0x49d40` for the block count in `mov r2, #0x80` at image
offset `0x31cc8`. Its one caller is in the database parse driver, and the core loads extensions when that driver
starts, so `rainbos_init` runs first. It tells the disk, and on flash rewrites the instruction to `mov r2, #0x20`
through `patch_word`, which checks the stock word first. It has no hooks and uses only API 1.0. It logs one line to
`RainbOS/load.txt`:

- `flash-cache: flash asks for 32 read-ahead blocks`
- `flash-cache: a hard disk keeps Apple's 128 blocks`
- `flash-cache: the disk is unknown; Apple's 128 blocks stay`
- `flash-cache: the cache request is not Apple's; left alone`, when another extension changed the word.

It tells the disk by the core's rule, from the model and firmware revision Apple keeps from the IDENTIFY reply in
the ATA device object at `*0x1041fb90`, at `+0x13` and `+0x3b`. A disk is a hard disk when the model names Toshiba,
Samsung or Hitachi or has a word starting `MK`, `HS`, `HTC`, `HTS` or `HMS` and a digit, unless the model or
revision says iFlash; any other disk is flash. The core keeps its own copy of the rule for the report's `disk:`
line, so a change to one should go to both. Each sample's `cache_blocks` shows how many blocks the cache got.

Safe boot loads no extension, so holding Menu and Play at boot gives Apple's cache back without removing the file.

## What it costs

The cache reads at most 8 MiB of a song ahead, so a song longer than that needs the disk again while it plays.
Flash wakes fast and the player's read-ahead takes `min(file remaining, cache capacity)`, so nothing else changes.
Two AAC files over 8 MiB restarted the development player with this cache; ticket 0057 found no firmware fault
behind it in the emulator, where they play, and the one fault a smaller cache reaches, Apple's read at the end of a
file, the core fixes at `0x57b98`. The player check is open in ticket 0128.

## Test

```sh
python3 core/test_memory.py
```

It boots the core with and without the extension on flash and on a hard disk, and with it in safe boot, and plays a
12.7 MB AAC song with `moov` last on flash past its first 8 MiB. With the extension on flash the menus have 18.4 MB
free and the cache 32 blocks; every other run keeps Apple's 95 blocks and 1.9 MB free.
