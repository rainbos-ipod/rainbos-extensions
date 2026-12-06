/* What Album Art's three parts share: Now Playing (album_art.c), Update Album Art (update.c) and the JPEG decoder
 * (jpeg.c). */

#ifndef ALBUM_ART_H
#define ALBUM_ART_H

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef int i32;
typedef unsigned short u16;
typedef short i16;
typedef unsigned char u8;
typedef unsigned long long u64;

extern int apple_current_volume(void);
extern int apple_open(int volume, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_seek(int fd, int offset, int whence);
extern void apple_close(int fd);

#define FROM_START (-1)
#define FROM_END 1
#define READ 1
#define WRITE 2

/* covers.bin, all little-endian: "RBA1", u16 version 2, side 48, rowbytes 12, depth 2, then u32 entry count, entry
 * offset, picture count, picture offset and 0. Entries are 12 bytes, sorted: u64 key, u32 picture index, or NO_ART
 * for an album scanned and found to have no art. An album with no entry arrived after the file was made. Version 1
 * has no NO_ART entries, so there an album with no entry has no art. */
#define COVERS_PATH "RainbOS\\art\\covers.bin"
/* Update Album Art writes the whole new file here, then copies it over covers.bin, then empties it. */
#define NEW_PATH "RainbOS\\art\\covers.new"
#define MAGIC 0x31414252
#define VERSION 2
#define HEADER_BYTES 32
#define ENTRY_BYTES 12
#define SIDE 48
#define ROWBYTES 12
#define PICTURE_BYTES (SIDE * ROWBYTES)
#define NO_ART 0xffffffffu

/* The microsecond counter. */
#define USEC_TIMER 0x60005010
#ifndef NOW_US
#define NOW_US() (*(volatile u32 *)USEC_TIMER)
#endif

/* Calls cost a long call each, so the compiler inlines freely; code run once a picture or less stays out of line. */
#define COLD __attribute__((noinline))

extern const struct rainbos_api *rb;

/* covers.bin as album_art.c has it open, fd -1 without it. */
extern int covers_fd;
extern u32 covers_version, covers_entries, covers_pictures, covers_picture_at;
/* Opens covers.bin and reads its header; first finishes a rewrite cut short. Returns 0, or -1 and logs why. */
int covers_open(void);
void covers_close(void);
/* Finds a key in covers.bin's entries: 1 and its picture index in *index, 0 if it has none, -1 on a failed read. */
int covers_find(u32 hi, u32 lo, u32 *index);
/* Now Playing looks its album up again at the next draw. */
void covers_changed(void);

/* FNV-1a 64 in two words, from FNV_HI, FNV_LO. */
#define FNV_HI 0xcbf29ce4u
#define FNV_LO 0x84222325u
void fnv(u32 *hi, u32 *lo, u32 byte);

u32 le32(const u8 *b);
u32 le16(const u8 *b);
void put_le32(u8 *b, u32 v);
/* a / b, with no divide instruction on the ARM7TDMI and no runtime to call. */
u32 udiv(u32 a, u32 b);

/* One window onto one file, shared by every reader: the iTunesDB, a song's tags, its picture, covers.bin. */
#define WINDOW_BYTES 1024
extern u8 window[WINDOW_BYTES];
extern u32 window_at, window_len;
void window_use(int fd);
/* n bytes at a file offset, n at most half the window: a pointer into the window, or 0 past the end or on an error. */
const u8 *window_get(u32 offset, u32 n);

/* The decoder: a baseline JPEG at `offset` in the window's file, reduced to a 48 x 48 picture. */
#define JPEG_MORE 0
#define JPEG_DONE 1
#define JPEG_BROKEN 2
#define JPEG_PROGRESSIVE 3
#define JPEG_UNSUPPORTED 4
/* Reads the headers up to the first scan of the luminance. */
int jpeg_start(u32 offset, u32 end);
/* Decodes until the picture is done or the counter passes `until`. */
int jpeg_step(u32 until);
/* The finished picture, dithered and packed in the screen's format. */
void jpeg_picture(u8 *out);
/* What it decoded: the size and the scale, 1, 2, 4 or 8. */
extern u32 jpeg_width, jpeg_height, jpeg_scale;
/* The decoder's 48 x 48 sums, which Update Album Art borrows while the decoder is idle. */
extern u16 jpeg_sums[SIDE * SIDE];

/* Update Album Art. */
void update_init(const struct rainbos_api *api);

#endif
