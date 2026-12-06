/* Crossfeed: mixes some of each channel into the other for headphone listening (ticket 0085, on the findings of
 * ticket 0048).
 *
 * Each output slot passes the DSP chain's site 0x115c1c as final 16-bit interleaved stereo, after the EQ, on the
 * CPU, for every format. With Crossfeed on, each frame becomes
 *
 *     left  = DIRECT x left  + CROSS x lowpass(right, 13 frames ago)
 *     right = DIRECT x right + CROSS x lowpass(left, 13 frames ago)
 *
 * with a one-pole low-pass at 700 Hz, CROSS 4.5 dB below DIRECT, and DIRECT + CROSS = 1, so no input can overflow:
 * the low-pass never overshoots its input, and each output is a weighted mean of two samples in range. The delay,
 * 0.29 ms at 44.1 kHz, stands for the time sound takes around the head; the low-pass for the head's shadow. With
 * Crossfeed off the handler returns before touching the slot, so the output is stock's.
 *
 * The switch is an item in Settings after Sound Check, kept in RainbOS\crossfeed.set. */

#include "rainbos.h"

typedef unsigned int u32;
typedef int s32;
typedef long long s64;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);

#define DELAY 13
/* 1 / (1 + 10^(-4.5 / 20)) in Q15, -4.06 dB, and the rest of one. */
#define DIRECT 20536
#define CROSS (32768 - DIRECT)
/* 1 - exp(-2 pi 700 / 44100) in Q16: the low-pass's step toward its input. */
#define LOWPASS 6221
/* The low-pass state holds samples with 14 fractional bits. */
#define LP_BITS 14

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)

/* The file: a magic word, then the value and its complement, so a torn or foreign file reads as Off. */
#define MAGIC 0x31464352u /* "RCF1" */
static const char PATH[] = "RainbOS\\crossfeed.set";

static volatile u32 on;
static volatile u32 restart;

/* The last DELAY frames as the slot held them, and each channel's low-pass state. */
static u32 ring[DELAY];
static u32 at;
static s32 lp_left, lp_right;

static s32 step(s32 lp, s32 sample)
{
    return lp + (s32)(((s64)(sample * (1 << LP_BITS) - lp) * LOWPASS) >> 16);
}

static s32 mix(s32 direct, s32 lp)
{
    return (direct * DIRECT + (s32)(((s64)lp * CROSS) >> LP_BITS) + (1 << 14)) >> 15;
}

void on_dsp_out(rainbos_u32 *r)
{
    u32 *frame = (u32 *)r[6];
    u32 frames = r[0] / 4;
    if (!on)
        return;
    if (restart) {
        restart = 0;
        for (u32 i = 0; i < DELAY; i++)
            ring[i] = 0;
        at = 0;
        lp_left = lp_right = 0;
    }
    /* Locals, so that the stores to the slot don't make the compiler reload the state each frame. */
    u32 i = at;
    s32 lp_l = lp_left, lp_r = lp_right;
    for (; frames; frames--, frame++) {
        u32 now = *frame, then = ring[i];
        ring[i] = now;
        if (++i == DELAY)
            i = 0;
        lp_l = step(lp_l, (short)then);
        lp_r = step(lp_r, (s32)then >> 16);
        *frame = (u32)(mix((short)now, lp_r) & 0xffff) | ((u32)mix((s32)now >> 16, lp_l) << 16);
    }
    at = i;
    lp_left = lp_l;
    lp_right = lp_r;
}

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

static void save(void)
{
    u32 file[3] = {MAGIC, on, ~on};
    if (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
        return;
    int fd = apple_open(apple_current_volume(), PATH, OPEN_WRITE);
    if (fd < 0)
        return;
    apple_write(fd, file, sizeof file);
    apple_close(fd);
}

static int choose(rainbos_u32 receiver, rainbos_u32 nargs, rainbos_u32 *argv, rainbos_u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    restart = 1;
    on = !on;
    save();
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn, label, id;
    restart = 1;
    load();
    fn = api->register_function(choose);
    label = api->register_string("Crossfeed");
    id = api->register_value(value);
    if (!fn || !label || !id || api->add_setting(RAINBOS_SETTING_SOUND_CHECK, RAINBOS_TAG_ID(fn), label, id)) {
        api->log("crossfeed: no room for the Settings item; Crossfeed left off");
        on = 0;
        return;
    }
    api->log(on ? "crossfeed: Crossfeed after Sound Check, On" : "crossfeed: Crossfeed after Sound Check, Off");
}
