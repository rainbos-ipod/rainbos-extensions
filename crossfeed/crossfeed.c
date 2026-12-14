/* Crossfeed: mixes some of each channel into the other for headphone listening (ticket 0085, on the findings of
 * ticket 0048).
 *
 * A stage in the core's audio chain (API 1.6), at RAINBOS_AUDIO_CROSSFEED: each output slot reaches it as final
 * 16-bit interleaved stereo, after the EQ, on the CPU, for every format. With Crossfeed on, each frame becomes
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
/* A model whose pins differ says how to read them in its rainbos.h. */
#ifndef RAINBOS_EXTERNAL_POWER
#define RAINBOS_EXTERNAL_POWER() (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
#endif

/* The file: a magic word, then the value and its complement, so a torn or foreign file reads as Off. */
#define MAGIC 0x31464352u /* "RCF1" */
static const char PATH[] = "RainbOS\\crossfeed.set";

static volatile u32 on;
static volatile u32 restart;

/* The state: the ring's next position as a byte offset, counting down, each channel's low-pass, and the last
 * DELAY frames as the slot held them. cf_run reads and writes it in this order. */
static struct {
    u32 at;
    s32 lp_left, lp_right;
    u32 ring[DELAY];
} state;

/* void cf_run(u32 *frame, u32 frames, void *state), frames at least 1: the loop, in ARM assembly. 35 instructions a
 * frame where clang's C took 44: the constants and the state stay in registers, and each multiply's Rs is one of
 * the constants, which the ARM7TDMI's multiplier finishes in two steps. Per frame, as above, with the low-pass
 * state holding LP_BITS fractional bits and each product kept to 64 bits, then 32:
 *
 *     lp_left += ((then_left << LP_BITS) - lp_left) * LOWPASS >> 16, and lp_right the same
 *     left     = (now_left * DIRECT + (lp_right * CROSS >> LP_BITS) + 2^14) >> 15, and right with lp_left
 *
 * r0 the frame, r1 the frames left, r2 the ring, r3 the ring offset, r4 lp_left, r5 lp_right, r6 LOWPASS, r7 CROSS,
 * r8 DIRECT, r9 the frame now, r10 the frame DELAY frames ago, r11, r12 and lr scratch. */
extern void cf_run(u32 *frame, u32 frames, void *state);
__asm__(
    "    .section .text.cf_run, \"ax\"\n"
    "    .global cf_run\n"
    "cf_run:\n"
    "    stmfd   sp!, {r4-r11, lr}\n"
    "    stmfd   sp!, {r2}\n"
    "    ldmia   r2!, {r3-r5}\n"
    "    mov     r6, #0x1800\n"
    "    orr     r6, r6, #0x4d\n"
    "    mov     r7, #0x2f00\n"
    "    orr     r7, r7, #0xc8\n"
    "    mov     r8, #0x5000\n"
    "    orr     r8, r8, #0x38\n"
    "1:  ldr     r9, [r0]\n"
    "    ldr     r10, [r2, r3]\n"
    "    str     r9, [r2, r3]\n"
    "    subs    r3, r3, #4\n"
    "    movmi   r3, #48\n"
    "    mov     r11, r10, lsl #16\n"
    "    rsb     r11, r4, r11, asr #2\n"
    "    smull   r12, lr, r11, r6\n"
    "    add     r4, r4, r12, lsr #16\n"
    "    add     r4, r4, lr, lsl #16\n"
    "    mov     r11, r10, asr #16\n"
    "    rsb     r11, r5, r11, lsl #14\n"
    "    smull   r12, lr, r11, r6\n"
    "    add     r5, r5, r12, lsr #16\n"
    "    add     r5, r5, lr, lsl #16\n"
    "    smull   r12, lr, r5, r7\n"
    "    mov     r12, r12, lsr #14\n"
    "    orr     r12, r12, lr, lsl #18\n"
    "    mov     r11, r9, lsl #16\n"
    "    mov     r11, r11, asr #16\n"
    "    mla     r12, r11, r8, r12\n"
    "    add     r12, r12, #0x4000\n"
    "    smull   r10, lr, r4, r7\n"
    "    mov     r10, r10, lsr #14\n"
    "    orr     r10, r10, lr, lsl #18\n"
    "    mov     r11, r9, asr #16\n"
    "    mla     r10, r11, r8, r10\n"
    "    add     r10, r10, #0x4000\n"
    "    mov     r12, r12, lsl #1\n"
    "    mov     r12, r12, lsr #16\n"
    "    mov     r10, r10, lsr #15\n"
    "    orr     r9, r12, r10, lsl #16\n"
    "    str     r9, [r0], #4\n"
    "    subs    r1, r1, #1\n"
    "    bne     1b\n"
    "    ldmfd   sp!, {r11}\n"
    "    stmia   r11, {r3-r5}\n"
    "    ldmfd   sp!, {r4-r11, pc}\n"
    "    .text\n");
_Static_assert(DELAY == 13 && LOWPASS == 0x184d && CROSS == 0x2fc8 && DIRECT == 0x5038 && LP_BITS == 14,
               "cf_run's constants");

/* An earlier stage, Mono Audio, may end the chain: the slot then passes with no frames, and the history no longer
 * follows the music. */
static int stage(rainbos_u32 *frame, rainbos_u32 frames)
{
    if (!frames)
        restart = 1;
    if (!on || !frames)
        return 0;
    if (restart) {
        restart = 0;
        state.at = 4 * (DELAY - 1);
        state.lp_left = state.lp_right = 0;
        for (u32 i = 0; i < DELAY; i++)
            state.ring[i] = 0;
    }
    cf_run(frame, frames, &state);
    return 0;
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
    if (!fn || !label || !id || api->add_setting(RAINBOS_SETTING_SOUND_CHECK, RAINBOS_TAG_ID(fn), label, id) ||
        api->add_audio(RAINBOS_AUDIO_CROSSFEED, stage)) {
        api->log("crossfeed: no room for the Settings item or the audio stage; Crossfeed left off");
        on = 0;
        return;
    }
    api->log(on ? "crossfeed: Crossfeed after Sound Check, On" : "crossfeed: Crossfeed after Sound Check, Off");
}
