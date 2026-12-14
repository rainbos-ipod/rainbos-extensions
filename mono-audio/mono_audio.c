/* Mono Audio: both channels mixed to the same signal in each ear, for a person with hearing in one ear or who shares
 * one earbud (ticket 0107).
 *
 * A stage in the core's audio chain (API 1.6), at RAINBOS_AUDIO_MONO, ahead of Crossfeed: each output slot reaches
 * it as final 16-bit interleaved stereo after Apple's EQ, and with Mono Audio on each frame becomes
 *
 *     left = right = (left + right) / 2, rounded down
 *
 * which no input can overflow. It then ends the chain for the slot, because Crossfeed on a mono signal only blurs
 * it; Crossfeed sees the slot pass with no frames and starts afresh when Mono Audio goes off. With Mono Audio off
 * it returns at once and the slot is stock's.
 *
 * The switch is an item in Settings after Sound Check, kept in RainbOS\mono.set. */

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
#define MAGIC 0x314f4d52u /* "RMO1" */
static const char PATH[] = "RainbOS\\mono.set";

static volatile u32 on;

/* void mono_run(u32 *frame, u32 frames), frames at least 1: each frame's halves, left low and right high, become
 * their mean. 10 instructions a frame:
 *
 *     sum  = (frame << 16 >> 16) + (frame >> 16), both arithmetic: left + right in 17 bits
 *     high = sum << 15 with bit 15 cleared: the mean, rounded down, in the high half
 *     frame = high | high >> 16 */
extern void mono_run(u32 *frame, u32 frames);
__asm__(
    "    .section .text.mono_run, \"ax\"\n"
    "    .global mono_run\n"
    "mono_run:\n"
    "1:  ldr     r2, [r0]\n"
    "    mov     r3, r2, lsl #16\n"
    "    mov     r3, r3, asr #16\n"
    "    add     r3, r3, r2, asr #16\n"
    "    mov     r2, r3, lsl #15\n"
    "    bic     r2, r2, #0x8000\n"
    "    orr     r2, r2, r2, lsr #16\n"
    "    str     r2, [r0], #4\n"
    "    subs    r1, r1, #1\n"
    "    bne     1b\n"
    "    mov     pc, lr\n"
    "    .text\n");

static int stage(rainbos_u32 *frames, rainbos_u32 count)
{
    if (!on || !count)
        return 0;
    mono_run(frames, count);
    return 1;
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
    if (RAINBOS_EXTERNAL_POWER())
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
    on = !on;
    save();
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn, label, id;
    load();
    fn = api->register_function(choose);
    label = api->register_string("Mono Audio");
    id = api->register_value(value);
    if (!fn || !label || !id || api->add_setting(RAINBOS_SETTING_SOUND_CHECK, RAINBOS_TAG_ID(fn), label, id) ||
        api->add_audio(RAINBOS_AUDIO_MONO, stage)) {
        api->log("mono-audio: no room for the Settings item or the audio stage; Mono Audio left off");
        on = 0;
        return;
    }
    api->log(on ? "mono-audio: Mono Audio after Sound Check, On" : "mono-audio: Mono Audio after Sound Check, Off");
}
