# Hold Menu

Holding Menu on any screen returns to the main menu. A pressed Menu still goes back one screen. It builds on the findings
of [ticket 0068](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/hold-menu.md).

## How it works

Holding Menu for about a second sends the key event `kHld` for Menu, and the firmware runs Apple's script 2120 for
it. The extension has no hooks. Its `rainbos_init` rewrites the four words of 2120's bytecode at image offset
`0x1bb168` through the core's `patch_word`, so that 2120 calls Apple's script 1868 with 1855: 1855 unwinds the screen
history to the main menu, or builds the main menu when none is on the stack, and 1868 runs it with screen
animations off. The unwind pops each screen with the pop a pressed Menu uses, so each screen's leave callback runs:
from Now Playing the song plays on, and the main menu shows Now Playing.

It checks all four words hold Apple's bytecode before it writes any. If one does not, for example because another
extension rewrote 2120, it writes nothing and logs `hold-menu: script 2120 is not stock; holding Menu left alone`.
Otherwise it logs `hold-menu: holding Menu goes to the main menu` to `RainbOS/load.txt`.

## What it costs

Holding Menu no longer toggles the backlight; that is what stock's 2120 did. The Backlight item on the main menu
still toggles it. A later version could keep both by toggling the backlight when the main menu is already on top.

On the full-screen status screens that unbind the hold (Apple's scripts 1930, 1986 and 2004), holding Menu does
nothing, as on stock.

## Test

```sh
python3 hold-menu/test_hold_menu.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini: 1.4.1's script 1972 is 3.1.1's 2120,
and the extension rewrites it with 1.4.1's script IDs from rainbos-mini's `sdk/apple.ld`.

Needs what `core/test_e2e.py` needs. It boots ten runs in rainbow-emu at once, about 25 s in all, and holds Menu deep
in Music, on Now Playing, in Settings and in Album Artists. Each must land on the same main menu as pressing Menu
back there does, and the main menu's submenus must then open the same. It also holds Menu with the extension removed,
and on Apple's firmware, and checks both stay on the screen they were on.

On the 4G Color (ticket 0237), `test_hold_menu_color.py` builds rainbos-color's core and the extension for
`ipod-4g-color` and runs eight runs: Menu held and pressed deep in Music, on Now Playing and in Settings, then a tour
of Music, Extras and Settings, and the control and stock runs. On 1.2.1 script 2120 is function `0x9f9`, its words at
`0x275cb0`, and it calls 1868 (`0x8ee`) with 1855 (`0x8e3`); the unwind the test watches is `0xc4ab0`.

```sh
python3 hold-menu/test_hold_menu_color.py
```
