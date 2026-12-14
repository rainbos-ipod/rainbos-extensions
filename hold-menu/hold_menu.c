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
 * stay; the new code returns before them. The script IDs and the member number are each model's, from its
 * sdk/apple.ld; the numbers in the comments are 3.1.1's. */
#define SCRIPT_HOLD_MENU APPLE_LD(apple_script_hold_menu)
#define G_HOLD APPLE_LD(apple_global_hold)             /* G[0x9ac], the hold handler's object */
#define M_BACKLIGHT APPLE_LD(apple_member_backlight)   /* its member 0xcd, the backlight toggle */
#define F_QUIET APPLE_LD(apple_function_quiet)         /* 1868, runs a function with screen animations off */
#define F_HOME APPLE_LD(apple_function_home)           /* 1855, unwinds the screen history to the main menu */
#define HI(id) (((id) >> 8) & 0xff)
#define LO(id) ((id) & 0xff)
#define WORDS 4

static const rainbos_u32 stock_words[WORDS] = {
    0x0010 | 0x3b << 16 | HI(G_HOLD) << 24,            /* length 0x10; 3b 09 ...      push G[0x9ac] */
    0x00003500 | M_BACKLIGHT << 24 | LO(G_HOLD),       /* ... ac; 35 00 cd            member 0xcd, the backlight toggle */
    0x00005439,                                        /* 39; 54 00 00                receiver; argument 0, the key event */
    0x0201003a,                                        /* 3a 00 01; 02                call with one argument; pop */
};

static const rainbos_u32 home_words[WORDS] = {
    0x0010 | 0x3b << 16 | HI(F_QUIET) << 24,           /* length 0x10; 3b 07 ...      push G[0x74c], script 1868 */
    0x3900 | 0x3b << 16 | HI(F_HOME) << 24 | LO(F_QUIET), /* ... 4c; 39; 3b 07 ...       receiver; push G[0x73f], script 1855 */
    0x01003a00 | LO(F_HOME),                           /* ... 3f; 3a 00 01            call 1868 with 1855 */
    0x02054302,                                        /* 02; 43 05; 02               pop; return true; the last byte is never reached */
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
