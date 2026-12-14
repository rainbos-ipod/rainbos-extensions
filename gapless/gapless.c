/* Gapless: plays an album from one track into the next with no silence and no fade (ticket 0077, on the findings of
 * ticket 0049, docs/research/gapless-between-tracks.md in rainbos-4g).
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
 *           keeps playing. On the 4G Color, arming also clears the word that makes 1.2.1 set up every track as for
 *           another decoder, which a disarm without a join puts back.
 *   UI:     on_command: play (5) passes, an EQ command that changes nothing (the interface resends both before each
 *           track) becomes a no-op, so the EQ's filter histories carry across the join, and anything else plays the
 *           ring out and disarms. on_play_stop: the play command neither fades, stops nor marks the output stopped.
 *   set-up: on_output_mode, on_ring_setup, on_track_start, on_track_started: the next track's set-up keeps the
 *           running output, its ring and the decoder-output counters; the handoff ends. on_other_decoder: a track
 *           that needs another decoder plays the ring out first, and its join keeps stock's gap.
 *   WAV:    on_wav_short, on_worker_dsp, on_worker_bytes: the WAV decoder's last, short slot goes through the DSP
 *           and out with only its real frames, not the zeros the decoder pads it with. (The core's WAV fix makes
 *           the decoder read that slot at all.)
 *   trim:   on_import, on_mp3_open, on_aac_open: each MP3 or AAC track's delay and count, from the database's mhit
 *           if it has them, else from the LAME tag or iTunSMPB, read when the decoder opens the file; an MP3's
 *           Info frame is skipped. on_track_started hands them to on_worker_dsp, which keeps only each track's
 *           audible frames, before the DSP.
 *
 * With Gapless off, on_request, on_eof_drain, on_wav_short and the opens do nothing, so nothing arms, nothing is
 * noted or trimmed and the tick keeps Apple's period: the joins are stock's. Turning it off during a handoff lets the
 * handoff finish.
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
 * next track's set-up (1 to 7 ms in the emulator) must fit in their 52 ms. A trimmed track's last slot is short, and
 * part of it waits for the next track, so it asks one slot earlier. */
#define LEAD_SLOTS 2u
#define TRIMMED_LEAD_SLOTS 3u

/* Engine fields, 3.1.1's, which the mini 2G's 1.4.1 shares (ticket 0230). The 4G Color's 1.2.1 has four bytes more
 * in the engine before + 0x1000, so each moves by 4 there (ticket 0236, checked against the code that reads each). */
#if defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#define ENGINE_QUEUE 0x2e84
#define ENGINE_RUNNING 0x1944
#define ENGINE_COUNTERS 0x194c
#define CMD 0x318
#define CMD_ARG 0x31c
#define CMD_ARG2 0x320
#define ENGINE_START_MODE 0x2998
/* The register site_gl_track_started stores into the running flag: 1.2.1 stores sl, 3.1.1 r0. */
#define STARTED_REG 10
/* 1.2.1's track set-up sets this word to 1, and while it is 1 the next track is set up as for another decoder even
 * when it needs the same one (0x150f0c), which stops the output. A handoff clears it, as 3.1.1 has no such word. */
#define ENGINE_REOPEN 0x34
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G)
#define ENGINE_QUEUE 0x2e80
#define ENGINE_RUNNING 0x1940
#define ENGINE_COUNTERS 0x1948
/* The command byte and its arguments, from the engine + 0x1000. */
#define CMD 0x314
#define CMD_ARG 0x318
#define CMD_ARG2 0x31c
#define ENGINE_START_MODE 0x2994
#define STARTED_REG 0
#else
#error "gapless: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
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
#define FROM_TRACK_SETUP APPLE_LD(apple_ring_setup_from_track)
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

/* Trimming. Apple's MP3 decoder plays its synthesis latency before the music; its AAC decoder starts at the second
 * packet, so one packet of the encoder's delay never plays. */
#define MP3_LATENCY 529u
#define AAC_SKIPPED 1024u
/* At most this many frames of a track's end wait in the output worker to start the next track's first slot, when
 * the next track's lead fills that slot. */
#define CARRY_MAX 512u
/* The database's timing is kept for this many tracks; the others are read from their files. */
#define TIMINGS 1024u
/* A decoder's engine is at + 4, and the engine's ENGINE_START_MODE, + 0x2994, is 4 when a track starts within itself,
 * not at its start. */
#define DECODER_ENGINE 4
#define START_WITHIN 4
/* The MP3 decoder's open, from the decoder + 0x3000: the audio offset it seeks to after its probe. */
#define MP3_AUDIO_OFFSET 0xbc4
/* The AAC decoder's + 0x18 holds the engine's file reader, and the reader's methods are at these offsets of its
 * vtable, relative to it. */
#define DECODER_READER 0x18
#define READ 8
#define SEEK 0x18
/* A word holding the preferences object, whose + 4 is the audio object; its + 0x2a8 is the playing entry, whose + 8 is
 * the next entry and + 0x20 the track record. */
#define PREFS APPLE_LD(apple_preferences)
#define PREFS_AUDIO 4
#define AUDIO_PLAYING 0x2a8
#define ENTRY_NEXT 8
#define ENTRY_RECORD 0x20
/* The importer's copy of an mhit header, at its sp + 0x424, in the CPU's byte order. */
#define IMPORT_MHIT 0x424
#define MHIT_PREGAP 0xb8
#define MHIT_SAMPLES 0xbc
#define MHIT_SAMPLES_HIGH 0xc0
#define MHIT_POSTGAP 0xc8

#define FOURCC(a, b, c, d) ((u32)(a) << 24 | (u32)(b) << 16 | (u32)(c) << 8 | (u32)(d))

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
    u32 open_lead;  /* the track a decoder has just opened: decoded frames before its first audible one, */
    u32 open_count; /* and its audible frames, 0 when it is not trimmed */
    u32 pending;    /* a track has started; the output worker's next slot is its first */
    u32 pending_lead, pending_count;
    u32 untrim;     /* a command may have moved the decoder: stop trimming the track the worker is in */
    u32 trimmed;    /* the track the decoder is in is trimmed */
#ifdef ENGINE_REOPEN
    u32 reopen;     /* the engine's ENGINE_REOPEN as the handoff armed */
#endif
};

static struct state state;
#define S (*(volatile struct state *)((u32)&state | 0x10000000u))

/* The database's timing words for the tracks that have them, by record, in import order. The importer on the CPU
 * writes them, the decoders' opens on the COP read them. */
struct timing {
    u32 record, delay, count;
};
static struct timing timings[TIMINGS];
static u32 timings_n;
#define T ((volatile struct timing *)((u32)timings | 0x10000000u))
#define TN (*(volatile u32 *)((u32)&timings_n | 0x10000000u))

/* The output worker's own, on the CPU: the track it is in, the frames of it decoded before this slot, and frames held
 * back for the next slot. */
static u32 cur_lead, cur_count, cur_pos;
static u32 carry[CARRY_MAX], carry_n;
static u32 out_slot, out_bytes;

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
 * and arm once the ring holds LEAD_SLOTS or fewer, TRIMMED_LEAD_SLOTS for a trimmed track. Until then the drain waits
 * as on stock, so the interface keeps showing the outgoing track, and Next, Play or a held Next pressed then act on
 * it as on stock. */
void on_eof_drain(rainbos_u32 *r)
{
    u32 queued = 0;
    if (!S.on || !word(r[4] + ENGINE_RUNNING))
        return;
    apple_ring_count(word(word(r[4] + ENGINE_QUEUE) + QUEUE_RING), &queued);
    if (queued > (S.trimmed ? TRIMMED_LEAD_SLOTS : LEAD_SLOTS))
        return;
#ifdef ENGINE_REOPEN
    S.reopen = word(r[4] + ENGINE_REOPEN);
    *(volatile u32 *)(r[4] + ENGINE_REOPEN) = 0;
#endif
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
    volatile unsigned char *cmd = byte(r[4] + CMD);
    if (*cmd != CMD_PLAY && *cmd != CMD_EQ_PRESET && *cmd != CMD_EQ_FLAGS && *cmd != CMD_NOTHING)
        S.untrim = 1;
    if (!S.armed)
        return;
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
#ifdef ENGINE_REOPEN
    *(volatile u32 *)(r[6] + ENGINE_REOPEN) = S.reopen;
#endif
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

/* The track set-up marks the output stopped (r0 = 0 into r8 + 0x940, the engine's + 0x1940; on the 4G Color sl, into
 * + 0x944). The output worker's next slot is the track's first: hand it the trim its decoder's open found. While
 * armed, put the counters back and keep the flag as it is; the handoff ends. */
void on_track_started(rainbos_u32 *r)
{
    /* A track that starts the output plays its lead: the output's first slot must be whole. */
    S.pending_lead = S.armed ? S.open_lead : 0;
    S.pending_count = S.open_count + (S.armed || !S.open_count ? 0 : S.open_lead);
    S.trimmed = S.open_count != 0;
    S.open_count = 0;
    S.pending = 1;
    if (!S.armed)
        return;
    for (u32 k = 0; k < 6; k++)
        *(volatile u32 *)(r[8] + ENGINE_COUNTERS - 0x1000 + counter(k)) = S.saved[k];
    r[STARTED_REG] = word(r[8] + ENGINE_RUNNING - 0x1000);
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

/* Frames of [pos, pos + n) before x. */
static u32 before(u32 x, u32 pos, u32 n)
{
    return x <= pos ? 0 : x - pos < n ? x - pos : n;
}

/* Whether the playing track has a track after it in the playing queue. */
static int next_track(void)
{
    u32 prefs = word(PREFS), audio = prefs ? word(prefs + PREFS_AUDIO) : 0;
    u32 entry = audio ? word(audio + AUDIO_PLAYING) : 0;
    return entry && word(entry + ENTRY_NEXT);
}

/* Before the output worker's DSP: r2 the slot, r3 its bytes, 16-bit stereo. A WAV track's short last slot keeps only
 * its real bytes. A trimmed track's slot keeps only its audible frames, moved to the slot's start after any frames
 * held back from the slot before, and the DSP and the output see only those. The slot has room for twice its frames.
 * Every slot plays at least one frame: the slot that holds a track's last audible frame holds back up to CARRY_MAX
 * of them when another track follows, for that track's first slot, which its lead may fill. */
void on_worker_dsp(rainbos_u32 *r)
{
    volatile u32 *s = (volatile u32 *)r[2];
    u32 n, a = 0, b, end = 0, total, emit, k;
    if (S.note_slot && S.note_slot == r[2])
        r[3] = S.note_bytes;
    if (S.pending) {
        cur_lead = S.pending_lead;
        cur_count = S.pending_count;
        cur_pos = 0;
        S.pending = 0;
    }
    if (S.untrim) {
        S.untrim = 0;
        cur_count = 0;
    }
    n = b = r[3] >> 2;
    if (cur_count) {
        u32 stop = cur_lead + cur_count;
        a = before(cur_lead, cur_pos, n);
        b = before(stop, cur_pos, n);
        end = cur_pos < stop && cur_pos + n >= stop;
        cur_pos += n;
    }
    total = carry_n + b - a;
    if (!total || (!carry_n && !a && b == n && !end))
        return;
    if (carry_n > a)
        for (k = b - a; k--;)
            s[carry_n + k] = s[a + k];
    else
        for (k = 0; k < b - a; k++)
            s[carry_n + k] = s[a + k];
    for (k = 0; k < carry_n; k++)
        s[k] = carry[k];
    if (a == b)
        emit = total - total / 2;
    else if (end && next_track())
        emit = total - (total / 2 < CARRY_MAX ? total / 2 : CARRY_MAX);
    else
        emit = total;
    for (carry_n = 0; emit + carry_n < total; carry_n++)
        carry[carry_n] = s[emit + carry_n];
    r[3] = emit << 2;
    out_slot = r[2];
    out_bytes = r[3];
}

/* After the DSP: r0 the bytes to submit, r4 the output queue. A short or trimmed slot goes out with its bytes. */
void on_worker_bytes(rainbos_u32 *r)
{
    u32 slot = word(r[4] + QUEUE_SLOT);
    if (S.note_slot && S.note_slot == slot) {
        r[0] = S.note_bytes;
        S.note_slot = 0;
    }
    if (out_slot && out_slot == slot) {
        r[0] = out_bytes;
        out_slot = 0;
    }
}

static u32 be32(const volatile unsigned char *p)
{
    return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
}

/* The playing track's timing words from the database, if the importer kept them. */
static int database_timing(u32 *delay, u32 *count)
{
    u32 prefs = word(PREFS), audio = prefs ? word(prefs + PREFS_AUDIO) : 0;
    u32 entry = audio ? word(audio + AUDIO_PLAYING) : 0, record = entry ? word(entry + ENTRY_RECORD) : 0;
    for (u32 k = 0; record && k < TN; k++)
        if (T[k].record == record) {
            *delay = T[k].delay;
            *count = T[k].count;
            return 1;
        }
    return 0;
}

/* The importer has made track record r0 from the mhit header at its sp + 0x424. Records come in ascending order, so
 * one at or below the last kept starts a new import. */
void on_import(rainbos_u32 *r)
{
    u32 mhit = (u32)SP(r) + IMPORT_MHIT, delay = word(mhit + MHIT_PREGAP), count = word(mhit + MHIT_SAMPLES);
    u32 n = TN;
    if (!r[0])
        return;
    if (n && r[0] <= T[n - 1].record)
        n = 0;
    if (count && !word(mhit + MHIT_SAMPLES_HIGH) && (delay || word(mhit + MHIT_POSTGAP)) && n < TIMINGS) {
        T[n].record = r[0];
        T[n].delay = delay;
        T[n].count = count;
        n++;
    }
    TN = n;
}

static int starts_within(u32 decoder)
{
    return *byte(word(decoder + DECODER_ENGINE) + ENGINE_START_MODE) == START_WITHIN;
}

static u32 divide(u32 n, u32 d)
{
    u32 q = 0, bit = 1;
    while (d < n && !(d & 0x80000000u)) {
        d <<= 1;
        bit <<= 1;
    }
    for (; bit; d >>= 1, bit >>= 1)
        if (n >= d) {
            n -= d;
            q |= bit;
        }
    return q;
}

/* LAME's CRC-16 of its tag. */
static u32 crc16(const volatile unsigned char *p, u32 n)
{
    u32 c = 0;
    while (n--) {
        c ^= *p++;
        for (u32 k = 0; k < 8; k++)
            c = c & 1 ? (c >> 1) ^ 0xa001 : c >> 1;
    }
    return c;
}

static const unsigned short MP3_KBPS[2][16] = {
    {0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0},
    {0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0},
};
static const unsigned short MP3_RATES[4][3] = {
    {11025, 12000, 8000}, {0, 0, 0}, {22050, 24000, 16000}, {44100, 48000, 32000}};

/* The MP3 decoder's open has read the first bytes at the audio offset, r8 the buffer and r0 their count; r5 the
 * decoder and r4 the decoder + 0x3000. A leading Xing or Info frame holds no audio: move the audio offset past it,
 * so the decoder starts at the music's first frame. Its delay and count come from the database if it has them, else
 * from LAME's tag in that frame, checked by the tag's CRC. */
void on_mp3_open(rainbos_u32 *r)
{
    const volatile unsigned char *f = (const volatile unsigned char *)r[8];
    u32 h, version, mpeg1, side, x, tag, delay, count, flags, at, spf, rate;
    S.open_count = 0;
    if (!S.on || (int)r[0] < 192 || starts_within(r[5]))
        return;
    h = be32(f);
    version = h >> 19 & 3;
    mpeg1 = version == 3;
    rate = MP3_RATES[version][h >> 10 & 3];
    if (h >> 21 != 0x7ff || (h >> 17 & 3) != 1 || !rate || !MP3_KBPS[mpeg1][h >> 12 & 15])
        return;
    side = (h >> 6 & 3) == 3 ? (mpeg1 ? 17 : 9) : (mpeg1 ? 32 : 17);
    x = 4 + side + (h >> 16 & 1 ? 0 : 2);
    tag = be32(f + x);
    if (tag != FOURCC('X', 'i', 'n', 'g') && tag != FOURCC('I', 'n', 'f', 'o')) {
        if (database_timing(&delay, &count)) {
            S.open_lead = delay + MP3_LATENCY;
            S.open_count = count;
        }
        return;
    }
    if (!database_timing(&delay, &count)) {
        spf = mpeg1 ? 1152 : 576;
        flags = be32(f + x + 4);
        at = x + 8 + (flags & 1 ? 4 : 0) + (flags & 2 ? 4 : 0) + (flags & 4 ? 100 : 0) + (flags & 8 ? 4 : 0);
        if (!(flags & 1) || at + 36 > r[0] || crc16(f, at + 34) != (u32)(f[at + 34] << 8 | f[at + 35]))
            return;
        delay = f[at + 21] << 4 | f[at + 22] >> 4;
        count = be32(f + x + 8) * spf;
        if (count <= delay + ((f[at + 22] & 15) << 8 | f[at + 23]))
            return;
        count -= delay + ((f[at + 22] & 15) << 8 | f[at + 23]);
    }
    *(volatile u32 *)(r[4] + MP3_AUDIO_OFFSET) +=
        divide((mpeg1 ? 144000 : 72000) * MP3_KBPS[mpeg1][h >> 12 & 15], rate) + (h >> 9 & 1);
    S.open_lead = delay + MP3_LATENCY;
    S.open_count = count;
}

/* The engine's file reader, as Apple's decoders call it. */
static int reader(u32 obj, u32 method, u32 a, u32 b)
{
    u32 vt = word(obj);
    return ((int (*)(u32, u32, u32))(vt + word(vt + method)))(obj, a, b);
}

static int read_at(u32 obj, u32 at, unsigned char *buf, u32 n)
{
    return reader(obj, SEEK, at, 0) >= 0 && reader(obj, READ, (u32)buf, n) == (int)n;
}

/* Buffers for reading an AAC file's atoms, kept off the COP's small stack. */
static unsigned char h[16], b[64];

/* Finds the next atom of `type` from *at to *end and narrows them to its body. */
static int atom(u32 obj, u32 type, u32 *at, u32 *end)
{
    u32 size, head;
    for (u32 n = 0; *at + 8 <= *end && n < 64; n++, *at += size) {
        if (!read_at(obj, *at, h, 8))
            return 0;
        size = be32(h);
        head = 8;
        if (size == 1) {
            if (!read_at(obj, *at + 8, h + 8, 8) || be32(h + 8))
                return 0;
            size = be32(h + 12);
            head = 16;
        } else if (!size) {
            size = *end - *at;
        }
        if (size < head || size > *end - *at)
            return 0;
        if (be32(h + 4) == type) {
            *end = *at + size;
            *at += head;
            return 1;
        }
    }
    return 0;
}

/* The next field of iTunSMPB's text: hexadecimal, at most 32 bits. */
static int hex(const unsigned char *s, u32 n, u32 *i, u32 *out)
{
    u32 v = 0, d = 0, c;
    while (*i < n && s[*i] == ' ')
        (*i)++;
    for (; *i < n && s[*i] != ' ' && s[*i]; (*i)++, d++) {
        c = s[*i];
        c = c >= '0' && c <= '9' ? c - '0' : (c | 0x20) >= 'a' && (c | 0x20) <= 'f' ? (c | 0x20) - 'a' + 10 : 16;
        if (c > 15 || v >> 28)
            return 0;
        v = v << 4 | c;
    }
    *out = v;
    return d > 0;
}

/* iTunSMPB, in moov/udta/meta/ilst/----: its text's second, third and fourth fields are the delay, the padding and
 * the count. Reads through the engine's file reader, just opened, and seeks it back to the start. */
static int itunsmpb(u32 obj, u32 *delay, u32 *count)
{
    u32 at = 0, end = 0xffffffffu, ok = 0, i = 0, skip, pad, len;
    if (atom(obj, FOURCC('m', 'o', 'o', 'v'), &at, &end) && atom(obj, FOURCC('u', 'd', 't', 'a'), &at, &end) &&
        atom(obj, FOURCC('m', 'e', 't', 'a'), &at, &end) && (at += 4) &&
        atom(obj, FOURCC('i', 'l', 's', 't'), &at, &end)) {
        for (u32 n = 0; n < 32 && !ok; n++) {
            u32 item = at, item_end = end, name = 0, name_end, data, data_end;
            if (!atom(obj, FOURCC('-', '-', '-', '-'), &item, &item_end))
                break;
            at = item_end;
            name = item, name_end = item_end, data = item, data_end = item_end;
            if (!atom(obj, FOURCC('n', 'a', 'm', 'e'), &name, &name_end) || name_end - name != 12 ||
                !read_at(obj, name, b, 12) || be32(b + 4) != FOURCC('i', 'T', 'u', 'n') ||
                be32(b + 8) != FOURCC('S', 'M', 'P', 'B') || !atom(obj, FOURCC('d', 'a', 't', 'a'), &data, &data_end) ||
                data_end - data <= 8)
                continue;
            len = data_end - data - 8 < sizeof b ? data_end - data - 8 : sizeof b;
            ok = read_at(obj, data + 8, b, len) && hex(b, len, &i, &skip) && hex(b, len, &i, delay) &&
                 hex(b, len, &i, &pad) && hex(b, len, &i, count);
        }
    }
    reader(obj, SEEK, 0, 0);
    return ok && *count;
}

/* The AAC decoder's open has opened the engine's file reader: r5 the decoder. Its delay and count come from the
 * database if it has them, else from iTunSMPB. */
void on_aac_open(rainbos_u32 *r)
{
    u32 delay, count;
    S.open_count = 0;
    if (!S.on || starts_within(r[5]))
        return;
    if (!database_timing(&delay, &count) && !itunsmpb(word(r[5] + DECODER_READER), &delay, &count))
        return;
    if (delay < AAC_SKIPPED)
        return;
    S.open_lead = delay - AAC_SKIPPED;
    S.open_count = count;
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
