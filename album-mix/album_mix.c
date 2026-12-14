/* Album Mix: an On/Off item in Settings, after Shuffle. With Shuffle set to Albums and Album Mix on, Shuffle plays
 * each album together with its songs shuffled. Apple's shuffle already has the mode, behind the settings' +0x93,
 * which nothing in 3.1.1 sets; the core fixes the mode's inner shuffle, and this supplies the flag in its place
 * when a shuffled play list starts. The value lives in RainbOS\albummix.set, so Apple's Preferences never hold it
 * and a stock firmware written over RainbOS never runs the mode. See rainbos-4g's
 * docs/research/album-shuffle.md (ticket 0047). */

#include "rainbos.h"

typedef unsigned int u32;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)
/* A model whose pins differ says how to read them in its rainbos.h. */
#ifndef RAINBOS_EXTERNAL_POWER
#define RAINBOS_EXTERNAL_POWER() (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
#endif

/* The file: a magic word, then the value and its complement, so a torn or foreign file reads as Off. */
#define MAGIC 0x31534252u /* "RBS1" */
static const char PATH[] = "RainbOS\\albummix.set";
static const char LABEL[] = "Album Mix";

static const struct rainbos_api *rb;
static u32 on;

static unsigned value(void)
{
    return on ? RAINBOS_STR_ON : RAINBOS_STR_OFF;
}

static void load(void)
{
    u32 file[3];
    int fd = apple_open(apple_current_volume(), PATH, OPEN_READ);
    if (fd < 0)
        return;
    if (apple_read(fd, file, sizeof file) == (int)sizeof file && file[0] == MAGIC && file[1] == ~file[2])
        on = file[1] & 1;
    apple_close(fd);
}

/* Returns 1 if the value reached the file. On external power it stays in memory until a change on battery. */
static int save(void)
{
    u32 file[3] = {MAGIC, on, ~on};
    if (RAINBOS_EXTERNAL_POWER())
        return 0;
    int fd = apple_open(apple_current_volume(), PATH, OPEN_WRITE);
    if (fd < 0)
        return 0;
    int saved = apple_write(fd, file, sizeof file) == (int)sizeof file;
    apple_close(fd);
    return saved;
}

static int choose(rainbos_u32 receiver, rainbos_u32 nargs, rainbos_u32 *argv, rainbos_u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    on = !on;
    int saved = save();
    rb->log(on ? (saved ? "album-mix: On, saved" : "album-mix: On, not saved")
               : (saved ? "album-mix: Off, saved" : "album-mix: Off, not saved"));
    return 1;
}

/* The shuffle reads its Albums flag next; r3 holds what it gets for the songs within each album. On the Video the
 * site is after both reads, and r3 holds the same. */
void on_shuffle_albums(rainbos_u32 *r)
{
    r[3] = on;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn, label, id;
    rb = api;
    load();
    fn = api->register_function(choose);
    label = api->register_string(LABEL);
    id = api->register_value(value);
    if (fn && label && id && !api->add_setting(RAINBOS_SETTING_SHUFFLE, RAINBOS_TAG_ID(fn), label, id))
        api->log(on ? "album-mix: Album Mix after Shuffle, On" : "album-mix: Album Mix after Shuffle, Off");
}
