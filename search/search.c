/* Search: shows Apple's own Search on the iPod 5G (ticket 0245).
 *
 * RetailOS 1.3 holds Search on every Video and asks one gate, apple_search_shown, whether to show it. The gate reads
 * the hardware version from sysinfo and answers 0 when its generation is 0xb and its board revision is below 0x11,
 * which is the 5G and the 5G Rev A, and 1 otherwise. Its three callers (the Music menu's builder, the main menu's
 * item mask and one more through a table) all go through it, so this changes the gate's 5G answer, one instruction,
 * movlo r0, #0, into movlo r0, #1. A 5.5G already gets 1, so on a 5.5G nothing is written.
 *
 * It is one word in code that runs after the extensions load, so it is patched from rainbos_init rather than hooked.
 * The Music menu is built each time it opens and asks the gate then. */

#include "rainbos.h"

extern int apple_search_shown(void);

#define GATE_5G_ANSWER APPLE_LD(apple_search_5g_no)
#define MOVLO_R0_0 0x33a00000u
#define MOVLO_R0_1 (MOVLO_R0_0 | 1)

void rainbos_init(const struct rainbos_api *api)
{
    if (apple_search_shown()) {
        api->log("search: this player already shows Search; nothing changed");
        return;
    }
    if (api->patch_word(GATE_5G_ANSWER, MOVLO_R0_0, MOVLO_R0_1)) {
        api->log("search: the Search gate is not stock; Search left hidden");
        return;
    }
    api->log("search: Search shows in Music");
}
