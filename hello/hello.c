/* The first RainbOS extension: the About screen shows "RainbOS" as its version, and Music ends with a Hello item
 * that logs a line when chosen. */

#include "rainbos.h"

/* The Music menu, Menu 0x25ee, and the action of its last item, Audiobooks. */
#define MUSIC_MENU_ID 0x25ee
#define AUDIOBOOKS_ACTION RAINBOS_TAG_ID(0x812)

static const char VERSION[] = "RainbOS";
static const char LABEL[] = "Hello";
static const struct rainbos_api *rb;

static int choose_hello(rainbos_u32 receiver, rainbos_u32 nargs, rainbos_u32 *argv, rainbos_u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    rb->log("hello: Hello chosen");
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned choose, label;
    rb = api;
    api->log("hello: the About screen's version reads RainbOS");
    choose = api->register_function(choose_hello);
    label = api->register_string(LABEL);
    if (choose && label && !api->add_menu_item(MUSIC_MENU_ID, AUDIOBOOKS_ACTION, RAINBOS_TAG_ID(choose), label))
        api->log("hello: Music ends with Hello");
}

/* At site_about_version the version has just been formatted as a C string at sp + 4, in a buffer of 100 bytes,
 * and the next instructions convert it for the screen. */
void on_about_version(rainbos_u32 *r)
{
    char *text = (char *)(RAINBOS_SP(r) + 4);
    for (unsigned i = 0; i < sizeof VERSION; i++)
        text[i] = VERSION[i];
}
