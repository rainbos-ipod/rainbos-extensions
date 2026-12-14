/* Volume Limit: a cap on how loud the headphones get, chosen in Settings (ticket 0208, designed in ticket 0203; the
 * design is in README.md and the firmware repository's docs/research/volume-limit.md).
 *
 * 3.1.1 sets the volume as the WM8975's analog headphone gain, registers 2 and 3, after every digital stage. The
 * hook on Apple's codec register write, site_codec_write, lowers the gain bits of any write to those registers above
 * the limit's to the limit's, so no track's volume adjustment, Sound Check trim or EQ takes the headphones past it,
 * and no sample changes. Apple's own volume ceiling, preferences + 0xb48, comes down to the limit's level as well,
 * so a quieter track stays quieter below the limit. The line out, the codec's other registers, is never touched.
 *
 * The limit is a position on the volume bar, which is linear in decibels: Off, then 95% down to 50% in 5% steps of
 * about 3 dB. It lives in two alternating files, RainbOS\vollim0.set and vollim1.set, so a torn write leaves the
 * previous limit. Settings > Reset All Settings sets it back to Off in both (ticket 0211). */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);
extern u32 apple_volume_set(u32 audio, u32 level, u32 balance, u32 force);

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does the list. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)
/* A model whose pins differ says how to read them in its rainbos.h. */
#ifndef RAINBOS_EXTERNAL_POWER
#define RAINBOS_EXTERNAL_POWER() (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
#endif

/* Apple's interface object, set before the extensions load: + 0x18 the preferences object, whose + 0xb48 is the
 * volume ceiling Apple sets at each start, 256 or 216 on EU players, and + 4 the audio object; and + 0x184c the
 * copy of the ceiling Now Playing's volume bar is drawn to, which 0x8ccb8 takes once at start-up. The audio object
 * holds the preferences object at + 0, the requested level at + 0x2770, the balance at + 0x2774 and the playing
 * entry at + 0x2a8. */
#define INTERFACE (*(volatile u32 *)APPLE_LD(apple_interface))
#define INTERFACE_PREFS 0x18
#define INTERFACE_BAR_CEILING 0x184c
#define PREFS_AUDIO 4
/* The 4G Color's 1.2.1 keeps the ceiling 0x10 bytes further on (ticket 0236: its 0x77344 reads + 0xb58 where 3.1.1's
 * 0x7048c reads + 0xb48); the mini 2G's 1.4.1 keeps + 0xb48 (ticket 0230). */
#if defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#define PREFS_CEILING 0xb58
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G)
#define PREFS_CEILING 0xb48
#else
#error "volume-limit: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
#define AUDIO_LEVEL 0x2770
#define AUDIO_BALANCE 0x2774
#define AUDIO_PLAYING 0x2a8
#define CEILING 256
#define CEILING_EU 216
/* The codec driver's headphone registers, and its cache of the last left input to the headphone gain, 0x14fae0
 * mode 2, which writes nothing while the input equals it. */
#define DRIVER_HP_LEFT 0xa
#define DRIVER_HP_RIGHT 0xb
#define CODEC_HP_CACHE (*(volatile u16 *)APPLE_LD(apple_codec_hp_cache))
#define CACHE_NONE 0xffff
/* A headphone gain register: bits 0 to 6 the gain, 0x79 0 dB in 1 dB steps, below 0x30 mute; bit 7 zero cross,
 * bit 8 update. */
#define GAIN_BITS 0x7f
#define GAIN_MUTE_BELOW 0x30

/* The limits: Off, then the percent of the volume bar. A limit's level is that part of Apple's full level, 256, and
 * its register is what Apple's 0x14fae0 makes of that level: 0x3e + 59 * (level / 2) / 121. */
#define LIMITS 11
static const u8 percent[LIMITS] = {0, 95, 90, 85, 80, 75, 70, 65, 60, 55, 50};
static const char *const label[LIMITS] = {"Off", "95%", "90%", "85%", "80%", "75%",
                                          "70%", "65%", "60%", "55%", "50%"};

/* The chosen row's mark: U+221A, which Apple's font draws as the check mark of Mac menus; it has no U+2713. */
#define MARK " \xe2\x88\x9a"

static u32 level(u32 limit) { return percent[limit] * CEILING / 100; }
static u32 cap(u32 limit) { return 0x3e + 59 * (level(limit) / 2) / 121; }

/* The files: a magic word, a generation and its complement, the percent and its complement. */
#define MAGIC 0x314c5652u /* "RVL1" */
#define FILE_WORDS 5
static const char *const path[2] = {"RainbOS\\vollim0.set", "RainbOS\\vollim1.set"};

static const struct rainbos_api *rb;
static u32 limit;
/* The cap the hook applies, 0 when Off. */
static volatile u32 cap_now;
/* The slot holding the newest good copy, or 2 for none, and its generation. */
static u32 newest = 2, generation;
static u32 prefs, apple_ceiling;
static unsigned value_id[LIMITS];
static u32 limit_saved;
static char row[LIMITS][8];

static u32 word(u32 address) { return *(volatile u32 *)address; }

/* At each write of a codec register: a headphone gain above the cap becomes the cap. A mute, the zero-cross and
 * update bits and every other register stay as Apple wrote them. */
void on_codec_write(u32 *r)
{
    u32 c = cap_now, reg = r[1], value = r[2], gain = value & GAIN_BITS;
    if (!c)
        return;
    if ((reg == *(volatile u8 *)(r[0] + DRIVER_HP_LEFT) || reg == *(volatile u8 *)(r[0] + DRIVER_HP_RIGHT)) &&
        gain >= GAIN_MUTE_BELOW && gain > c)
        r[2] = (value & ~GAIN_BITS) | c;
}

static u32 limit_of(u32 p)
{
    for (u32 i = 0; i < LIMITS; i++)
        if (percent[i] == p)
            return i;
    return LIMITS;
}

/* Reads one slot: 1 and its generation and limit if it holds a good copy, 0 if not, 2 if it is missing. */
static u32 read_slot(u32 slot, u32 *gen, u32 *lim)
{
    u32 f[FILE_WORDS];
    int fd = apple_open(apple_current_volume(), path[slot], OPEN_READ);
    u32 good;
    if (fd < 0)
        return 2;
    good = apple_read(fd, f, sizeof f) == (int)sizeof f && f[0] == MAGIC && f[1] == ~f[2] && f[3] == ~f[4] &&
           limit_of(f[3]) < LIMITS;
    apple_close(fd);
    if (good) {
        *gen = f[1];
        *lim = limit_of(f[3]);
    }
    return good;
}

/* The newest good copy, by generation; a generation that has wrapped still counts as newer. Returns 1 when a slot
 * held something that is not a good copy. */
static u32 load(void)
{
    u32 gen[2], lim[2], got[2], damaged = 0;
    for (u32 s = 0; s < 2; s++) {
        got[s] = read_slot(s, &gen[s], &lim[s]);
        damaged |= got[s] == 0;
    }
    for (u32 s = 0; s < 2; s++)
        if (got[s] == 1 && (newest == 2 || (int)(gen[s] - generation) > 0)) {
            newest = s;
            generation = gen[s];
            limit = lim[s];
        }
    return damaged;
}

/* Writes the limit to the slot that does not hold the newest good copy, so a torn write leaves that copy. Returns 1
 * if it reached the file. */
static u32 write_limit(void)
{
    u32 slot = newest == 0 ? 1 : 0, gen = generation + 1;
    u32 f[FILE_WORDS] = {MAGIC, gen, ~gen, percent[limit], ~(u32)percent[limit]};
    int fd, wrote;
    fd = apple_open(apple_current_volume(), path[slot], OPEN_WRITE);
    if (fd < 0)
        return 0;
    wrote = apple_write(fd, f, sizeof f) == (int)sizeof f;
    apple_close(fd);
    if (wrote) {
        newest = slot;
        generation = gen;
    }
    return wrote;
}

/* The list's save. On external power the limit stays in memory, as the core's writes do. */
static u32 save(void)
{
    return RAINBOS_EXTERNAL_POWER() ? 0 : write_limit();
}

/* Apple's ceiling and the bar's copy of it: the smaller of Apple's own and the limit's level. */
static void set_ceiling(u32 bar)
{
    u32 c = apple_ceiling;
    if (!prefs)
        return;
    if (limit && level(limit) < c)
        c = level(limit);
    *(volatile u32 *)(prefs + PREFS_CEILING) = c;
    if (bar && INTERFACE)
        *(volatile u32 *)(INTERFACE + INTERFACE_BAR_CEILING) = c;
}

/* A lower limit reaches what plays now: Apple's volume path runs again with force set, clamping the level to the new
 * ceiling, and the codec driver's cache is spoiled first, so that it writes the gain even when the level it gets
 * has not changed, which the hook then caps. With nothing loaded to play it waits for the next play, as the codec
 * does. */
static void reach_codec(void)
{
    u32 audio = prefs ? word(prefs + PREFS_AUDIO) : 0;
    if (!audio || word(audio) != prefs || !word(audio + AUDIO_PLAYING))
        return;
    CODEC_HP_CACHE = CACHE_NONE;
    apple_volume_set(audio, word(audio + AUDIO_LEVEL), word(audio + AUDIO_BALANCE), 1);
}

static unsigned value(void)
{
    return limit ? value_id[limit] : RAINBOS_STR_OFF;
}

static const char *row_text(unsigned r)
{
    return row[r];
}

static void format_rows(void)
{
    for (u32 r = 0; r < LIMITS; r++) {
        const char *p = label[r];
        char *q = row[r];
        while (*p)
            *q++ = *p++;
        if (r == limit)
            for (const char *m = MARK; *m; m++)
                *q++ = *m;
        *q = 0;
    }
}

/* Select on a row: the limit applies at once. A lower one reaches the song playing; a higher one waits for the
 * wheel, so the music never jumps louder. */
static void choose(unsigned r)
{
    u32 was = limit, lower = r && (!was || percent[r] < percent[was]);
    if (r >= LIMITS || r == was)
        return;
    limit = r;
    cap_now = r ? cap(r) : 0;
    set_ceiling(1);
    if (lower)
        reach_codec();
    format_rows();
    rb->redraw_row(was);
    rb->redraw_row(r);
}

/* Menu, or any other way out of the list: save once, if the limit changed. */
static void closed(void)
{
    if (limit == limit_saved)
        return;
    if (save())
        limit_saved = limit;
    else
        rb->log("volume-limit: the limit changed, not saved");
}

/* Settings > Reset All Settings, as Apple is about to put its preferences back to their defaults: the limit goes
 * back to Off with them, and Apple's ceiling and the bar's copy, which Apple's reset leaves, go back to Apple's. Off
 * goes to both files, the older first, so a torn write leaves Off in the other, on battery and on FireWire or USB
 * power alike (ticket 0267). The core's rule against writing on external power is there because a computer may
 * have the volume mounted; this runs from Apple's menu in the interface task, and Apple leaves its menus while a
 * computer has the volume ("Do not disconnect"), so no computer should hold it here. rainbow-emu shows that for a
 * computer on USB; a computer on FireWire is unchecked until a player test, since the emulator has no FireWire bus.
 * A song playing keeps its gain until the wheel moves, as with any higher limit. */
void on_reset_all_settings(u32 *r)
{
    (void)r;
    limit = 0;
    cap_now = 0;
    set_ceiling(1);
    if (!limit_saved)
        return;
    if (write_limit()) {
        limit_saved = 0;
        write_limit();
    } else {
        rb->log("volume-limit: Reset All Settings, Off not saved");
    }
}

static struct rainbos_list list = {0, LIMITS, row_text, choose, closed};

static int open_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    format_rows();
    rb->open_list(&list);
    return 1;
}

static void log_limit(void)
{
    static char line[] = "volume-limit: Volume Limit after EQ, 95% (register 0x79)";
    static const char hex[] = "0123456789abcdef";
    char *p;
    if (!limit) {
        rb->log("volume-limit: Volume Limit after EQ, Off");
        return;
    }
    for (p = line; *p != ','; p++)
        ;
    p[2] = label[limit][0];
    p[3] = label[limit][1];
    for (; *p != 'x'; p++)
        ;
    p[1] = hex[cap(limit) >> 4];
    p[2] = hex[cap(limit) & 15];
    rb->log(line);
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn;
    u32 damaged;
    rb = api;
    damaged = load();
    limit_saved = limit;
    if (INTERFACE)
        prefs = word(INTERFACE + INTERFACE_PREFS);
    if (prefs && (word(prefs + PREFS_CEILING) == CEILING || word(prefs + PREFS_CEILING) == CEILING_EU))
        apple_ceiling = word(prefs + PREFS_CEILING);
    else
        prefs = 0;
    fn = api->register_function(open_list);
    list.title = api->register_string("Volume Limit");
    value_id[0] = api->register_value(value);
    for (u32 i = 1; i < LIMITS; i++)
        value_id[i] = api->register_string(label[i]);
    for (u32 i = 0; i < LIMITS; i++)
        if (!value_id[i])
            fn = 0;
    if (!fn || !list.title || api->add_setting(RAINBOS_SETTING_EQ, RAINBOS_TAG_ID(fn), list.title, value_id[0])) {
        api->log("volume-limit: no room for the Settings item; Volume Limit left off");
        limit = 0;
        return;
    }
    if (damaged && newest == 2)
        api->log("volume-limit: RainbOS\\vollim0.set and vollim1.set hold no good copy; Volume Limit Off");
    if (!prefs)
        api->log("volume-limit: Apple's volume ceiling not found; the limit caps the codec alone");
    cap_now = limit ? cap(limit) : 0;
    set_ceiling(0);
    log_limit();
}
