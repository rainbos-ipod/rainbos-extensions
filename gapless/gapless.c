/* Gapless: plays an album from one track into the next with no silence and no fade (ticket 0077, on the findings of
 * ticket 0049, docs/research/gapless-between-tracks.md in the installer repository).
 *
 * On stock, the engine (on the COP) waits at a track's end until its output ring of 8 slots is empty, enters state 2,
 * and the TX plays silence; the interface (on the CPU) notices on its next 500 ms music tick, or later when the tick
 * is busy saving the Preferences, and sends play command 5, which fades and stops the output and rebuilds it for the
 * next track. With Gapless on:
 *
 *   near:   on_request, on_tick, on_prefs_save: from 2 s before a track's end the music tick runs every 20 ms, and
 *           the once-a-play Preferences save waits for a tick after the join.
 *   end:    on_eof_drain: the end-of-file drain stops waiting at once and arms the handoff; stock enters state 2
 *           with the ring still full. on_tx_mode: while armed, the TX does not read state 2 as stopped, so the ring
 *           keeps playing.
 *   UI:     on_command: play (5) passes, an EQ command that changes nothing (the interface resends both before each
 *           track) becomes a no-op, so the EQ's filter histories carry across the join, and anything else plays the
 *           ring out and disarms. on_play_stop: the play command neither fades, stops nor marks the output stopped.
 *   set-up: on_output_mode, on_ring_setup, on_track_start, on_track_started: the next track's set-up keeps the
 *           running output, its ring and the decoder-output counters; the handoff ends. on_other_decoder: a track
 *           that needs another decoder plays the ring out first, and its join keeps stock's gap.
 *   WAV:    on_wav_short, on_worker_dsp, on_worker_bytes: the WAV decoder's last, short slot goes through the DSP
 *           and out with only its real frames, not the zeros the decoder pads it with. (The core's WAV fix makes
 *           the decoder read that slot at all.)
 *
 * With Gapless off, on_request, on_eof_drain and on_wav_short do nothing, so nothing arms, nothing is noted and the
 * tick keeps Apple's period: the joins are stock's. Turning it off during a handoff lets the handoff finish.
 *
 * The switch is an item in Settings after Repeat, kept in RainbOS\gapless.set. */

#include "rainbos.h"

typedef unsigned int u32;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);
extern u32 apple_ring_empty(u32 queue);
extern void apple_engine_wait(u32 engine);
extern void apple_ring_count(u32 ring, u32 *slots);
extern int apple_request_position(u32 request, u32 *ms);

#define FAST_MS 20u
#define SLOW_MS 500u
/* Fast ticks after a track starts, half a second: a finished request no longer reports its end, and the next one
 * may end soon. */
#define HOLD_TICKS 25u
/* The tick looks once per 500 ms, a new period takes effect from the next tick, and the Preferences save runs before
 * the look in the same tick: two ticks ahead and then some. */
#define NEAR_MS 2000u

/* The slots of the outgoing track still to play when the next one is asked for: the interface's tick (20 ms) and the
 * next track's set-up (1 to 7 ms in the emulator) must fit in their 52 ms. */
#define LEAD_SLOTS 2u

/* Engine fields. */
#define ENGINE_QUEUE 0x2e80
#define ENGINE_RUNNING 0x1940
#define ENGINE_COUNTERS 0x1948
/* The command byte and its arguments, from the engine + 0x1000. */
#define CMD 0x314
#define CMD_ARG 0x318
#define CMD_ARG2 0x31c
#define CMD_PLAY 5
#define CMD_NOTHING 3
#define CMD_EQ_PRESET 0x1f
#define CMD_EQ_FLAGS 0x1a
/* The output queue's loaded EQ preset, five bytes, and its EQ flags. */
#define QUEUE_EQ_PRESET 0x678
#define QUEUE_EQ_FLAGS 0xe8
/* The output queue's ring. */
#define QUEUE_RING 0x60
/* The output worker's slot, in its queue. */
#define QUEUE_SLOT 0xdc
/* A request's length in ms. */
#define REQUEST_LENGTH 0x294
/* 0x14ce68's return address in the engine's track set-up, and a slot stride above the ring's maximum. */
#define FROM_TRACK_SETUP 0x11640c
#define NO_STRIDE 0x7fffffffu
/* 0x113090's mode outside 0 to 2: its early exit. */
#define OUTPUT_KEEP 3

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)

/* The file: a magic word, then the value and its complement, so a torn or foreign file reads as Off. */
#define MAGIC 0x314c4752u /* "RGL1" */
static const char PATH[] = "RainbOS\\gapless.set";

/* r[0] to r[12], then lr; the site's sp is &r[14]. */
#define SP(r) (&(r)[14])

/* Both cores read and write this, so it is reached through SDRAM's uncached window. */
struct state {
    u32 on;
    u32 armed;      /* the outgoing track's ring still plays and the next track joins it */
    u32 near;       /* a request was within NEAR_MS of its end at the last tick: the tick runs fast */
    u32 near_next;  /* near, gathered over this tick's requests */
    u32 hold;       /* fast ticks still owed to a track that started or ended */
    u32 fast;       /* the tick's period is FAST_MS */
    u32 note_slot;  /* the slot the WAV decoder's last, short read went to */
    u32 note_bytes; /* and its real bytes */
    u32 saved[6];   /* the engine's decoder-output counters, kept across a handoff */
};

static struct state state;
#define S (*(volatile struct state *)((u32)&state | 0x10000000u))

static inline u32 word(u32 a) { return *(volatile u32 *)a; }
static inline volatile unsigned char *byte(u32 a) { return (volatile unsigned char *)a; }

/* The six counters, at + 0x1948 to + 0x1958 and + 0x1960. */
static inline u32 counter(u32 k) { return 4 * (k < 5 ? k : 6); }

/* Plays the ring out, as the stock drain does. The TX keeps playing while armed, so this comes before disarming. */
static void drain(u32 engine)
{
    while (!apple_ring_empty(word(engine + ENGINE_QUEUE)))
        apple_engine_wait(engine);
}

/* The music tick looks at a request r4. */
void on_request(rainbos_u32 *r)
{
    u32 ms = 0, len = word(r[4] + REQUEST_LENGTH);
    if (!S.on)
        return;
    if (len && !apple_request_position(r[6], &ms) && ms + NEAR_MS >= len)
        S.near_next = 1;
}

/* The music tick restarts its timer r1. */
void on_tick(rainbos_u32 *r)
{
    S.near = S.near_next || S.hold;
    S.near_next = 0;
    if (S.hold)
        S.hold--;
    if (S.near || S.fast) {
        *(volatile u32 *)(r[1] + 4) = S.near ? FAST_MS : SLOW_MS;
        S.fast = S.near;
    }
}

/* The Preferences save's flag r1: near a track's end, read it as clear. It stays set, so the save runs on a tick
 * after the join. */
void on_prefs_save(rainbos_u32 *r)
{
    if (S.near)
        r[1] = 0;
}

/* The end-of-file drain, r4 the engine, tests the ring after each wait step: with the output running, stop waiting
 * and arm once the ring holds LEAD_SLOTS or fewer. Until then the drain waits as on stock, so the interface keeps
 * showing the outgoing track, and Next, Play or a held Next pressed then act on it as on stock. */
void on_eof_drain(rainbos_u32 *r)
{
    u32 queued = 0;
    if (!S.on || !word(r[4] + ENGINE_RUNNING))
        return;
    apple_ring_count(word(word(r[4] + ENGINE_QUEUE) + QUEUE_RING), &queued);
    if (queued > LEAD_SLOTS)
        return;
    S.armed = 1;
    S.hold = HOLD_TICKS;
    r[0] = 1;
}

/* The TX's play-mode query: while armed, state 2 is not stopped. */
void on_tx_mode(rainbos_u32 *r)
{
    if (S.armed)
        r[0] = 0;
}

/* The engine's command: r6 the engine, r4 the engine + 0x1000. */
void on_command(rainbos_u32 *r)
{
    if (!S.armed)
        return;
    volatile unsigned char *cmd = byte(r[4] + CMD);
    u32 queue = word(r[6] + ENGINE_QUEUE);
    if (*cmd == CMD_PLAY)
        return;
    if (*cmd == CMD_EQ_PRESET) {
        int same = 1;
        for (u32 k = 0; k < 5; k++)
            same &= *byte(queue + QUEUE_EQ_PRESET + k) == *byte(r[4] + CMD_ARG + k);
        if (same)
            *cmd = CMD_NOTHING;
        return;
    }
    if (*cmd == CMD_EQ_FLAGS) {
        u32 flags = word(queue + QUEUE_EQ_FLAGS), bits = *byte(r[4] + CMD_ARG);
        if ((word(r[4] + CMD_ARG2) ? flags | bits : flags & ~bits) == flags)
            *cmd = CMD_NOTHING;
        return;
    }
    drain(r[6]);
    S.armed = 0;
}

/* The play command's stop tests the running flag r0: zero takes stock's path for a stopped output, which in state 2
 * neither fades, stops nor clears the flag. */
void on_play_stop(rainbos_u32 *r)
{
    if (S.armed)
        r[0] = 0;
}

/* Before the track set-up calls 0x113090(output, r1, 2): its early exit skips the output-pointer reset and the
 * driver message that clears the FIFO. */
void on_output_mode(rainbos_u32 *r)
{
    if (S.armed)
        r[1] = OUTPUT_KEEP;
}

/* Before 0x14ce68 calls the ring set-up with the stride r5: a stride above the ring's maximum makes it return 8,
 * the caller's exit that skips the rebuild; r5 is restored on that exit. Only for the engine's track set-up. */
void on_ring_setup(rainbos_u32 *r)
{
    if (S.armed && SP(r)[7] == FROM_TRACK_SETUP)
        r[5] = NO_STRIDE;
}

/* Before the track set-up zeroes the decoder-output counters of engine r5. A track that starts may be short: the
 * tick that restarts the timer runs before the look that finds a request near its end, so the tick runs fast from
 * the next restart on without waiting for that look. */
void on_track_start(rainbos_u32 *r)
{
    if (S.on)
        S.hold = HOLD_TICKS;
    if (S.armed)
        for (u32 k = 0; k < 6; k++)
            S.saved[k] = word(r[5] + ENGINE_COUNTERS + counter(k));
}

/* The track set-up marks the output stopped (r0 = 0 into r8 + 0x940, the engine's + 0x1940): put the counters back
 * and keep the flag as it is. The handoff ends. */
void on_track_started(rainbos_u32 *r)
{
    if (!S.armed)
        return;
    for (u32 k = 0; k < 6; k++)
        *(volatile u32 *)(r[8] + ENGINE_COUNTERS - 0x1000 + counter(k)) = S.saved[k];
    r[0] = word(r[8] + ENGINE_RUNNING - 0x1000);
    S.armed = 0;
}

/* The next track needs another decoder and stock is about to stop the output, r5 the engine: play the ring out. */
void on_other_decoder(rainbos_u32 *r)
{
    if (S.armed) {
        drain(r[5]);
        S.armed = 0;
    }
}

/* The WAV decoder's last read is short: r8 the slot, r6 its real bytes. */
void on_wav_short(rainbos_u32 *r)
{
    if (!S.on)
        return;
    S.note_bytes = r[6];
    S.note_slot = r[8];
}

/* Before the output worker's DSP: r2 the slot, r3 its bytes. The DSP and EQ see only a short slot's real bytes. */
void on_worker_dsp(rainbos_u32 *r)
{
    if (S.note_slot && S.note_slot == r[2])
        r[3] = S.note_bytes;
}

/* After the DSP: r0 the bytes to submit, r4 the output queue. A short slot goes out with its real bytes. */
void on_worker_bytes(rainbos_u32 *r)
{
    if (S.note_slot && S.note_slot == word(r[4] + QUEUE_SLOT)) {
        r[0] = S.note_bytes;
        S.note_slot = 0;
    }
}

static unsigned value(void)
{
    return S.on ? RAINBOS_STR_ON : RAINBOS_STR_OFF;
}

static void load(void)
{
    u32 file[3];
    int fd = apple_open(apple_current_volume(), PATH, OPEN_READ);
    if (fd < 0)
        return;
    if (apple_read(fd, file, sizeof file) == (int)sizeof file && file[0] == MAGIC && file[1] == ~file[2])
        S.on = file[1] & 1;
    apple_close(fd);
}

static void save(void)
{
    u32 on = S.on, file[3] = {MAGIC, on, ~on};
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
    S.on = !S.on;
    save();
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn, label, id;
    load();
    fn = api->register_function(choose);
    label = api->register_string("Gapless");
    id = api->register_value(value);
    if (!fn || !label || !id || api->add_setting(RAINBOS_SETTING_REPEAT, RAINBOS_TAG_ID(fn), label, id)) {
        api->log("gapless: no room for the Settings item; Gapless left off");
        S.on = 0;
        return;
    }
    api->log(S.on ? "gapless: Gapless after Repeat, On" : "gapless: Gapless after Repeat, Off");
}
