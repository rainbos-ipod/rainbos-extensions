/* Hold Menu: holding Menu on any screen returns to the main menu (ticket 0081, findings in ticket 0068).
 *
 * Holding Menu for about a second sends the key event kHld for Menu, key 0x6e, and start-up script 1928 binds that
 * to script 2120. Stock 2120 runs the controller's member 0xcd, the hardware-key backlight toggle. This rewrites
 * 2120's code in RAM to call 1868(1855): 1855 unwinds the screen history to the main menu's node, running each
 * screen's leave callback as a pressed Menu would, or builds the main menu when none is on the stack, and 1868 runs
 * it with screen animations off. A pressed Menu sends kUp, which runs 1860, and is left alone.
 *
 * It is bytecode, not an instruction, so it is patched from rainbos_init rather than hooked. */

#include "rainbos.h"

/* Script 2120's code-length half-word and the first 14 of its 16 code bytes. The last two, 43 05, return true and
 * stay; the new code returns before them. */
#define SCRIPT_HOLD_MENU APPLE_LD(apple_script_hold_menu)
#define WORDS 4

static const rainbos_u32 stock_words[WORDS] = {
    0x093b0010, /* length 0x10; 3b 09 ...      push G[0x9ac] */
    0xcd0035ac, /* ... ac; 35 00 cd            member 0xcd, the backlight toggle */
    0x00005439, /* 39; 54 00 00                receiver; argument 0, the key event */
    0x0201003a, /* 3a 00 01; 02                call with one argument; pop */
};

static const rainbos_u32 home_words[WORDS] = {
    0x073b0010, /* length 0x10; 3b 07 ...      push G[0x74c], script 1868 */
    0x073b394c, /* ... 4c; 39; 3b 07 ...       receiver; push G[0x73f], script 1855 */
    0x01003a3f, /* ... 3f; 3a 00 01            call 1868 with 1855 */
    0x02054302, /* 02; 43 05; 02               pop; return true; the last byte is never reached */
};

void rainbos_init(const struct rainbos_api *api)
{
    /* Check every word before writing any: a refusal halfway would leave 2120 half-rewritten, and the VM would
     * run it on the next hold. patch_word with value equal to expect only checks. */
    for (unsigned i = 0; i < WORDS; i++)
        if (api->patch_word(SCRIPT_HOLD_MENU + 4 * i, stock_words[i], stock_words[i])) {
            api->log("hold-menu: script 2120 is not stock; holding Menu left alone");
            return;
        }
    for (unsigned i = 0; i < WORDS; i++)
        api->patch_word(SCRIPT_HOLD_MENU + 4 * i, stock_words[i], home_words[i]);
    api->log("hold-menu: holding Menu goes to the main menu");
}
