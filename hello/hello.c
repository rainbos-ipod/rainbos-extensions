/* The first RainbOS extension: the About screen shows "RainbOS" as its version. */

#include "rainbos.h"

static const char VERSION[] = "RainbOS";

void rainbos_init(const struct rainbos_api *api)
{
    api->log("hello: the About screen's version reads RainbOS");
}

/* At site_about_version the version has just been formatted as a C string at sp + 4, in a buffer of 100 bytes,
 * and the next instructions convert it for the screen. */
void on_about_version(rainbos_u32 *r)
{
    char *text = (char *)(RAINBOS_SP(r) + 4);
    for (unsigned i = 0; i < sizeof VERSION; i++)
        text[i] = VERSION[i];
}
