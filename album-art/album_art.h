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
extern int apple_opendir(int volume, const char *path, int a, int b, int c);
extern int apple_readdir(int dir, char *buf, u32 chars);
extern int apple_closedir(int dir);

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

/* The microsecond counter; test_native.py's harness supplies its own. */
#define USEC_TIMER 0x60005010
#ifndef NOW_US
#ifdef NATIVE_TEST
u32 native_now(void);
#define NOW_US() native_now()
#else
#define NOW_US() (*(volatile u32 *)USEC_TIMER)
#endif
#endif

/* Calls cost a long call each, so the compiler inlines freely; code run once a picture or less stays out of line. */
#define COLD __attribute__((noinline))

extern const struct rainbos_api *rb;

/* Where Update Album Art keeps FNV-1a 64 of covers.bin as it was when covers.new was made from it, 8 bytes, high
 * word first. A whole covers.new is copied over covers.bin only while covers.bin is still that file. */
#define BASE_PATH "RainbOS\\art\\covers.base"
/* Apple's open fails with -12 for a file that is not there, and with -12, -19 or -1 at times for one that is
 * (core/README.md), so whether a file in RainbOS\\art is there comes from listing the folder: 1 if it is not, 0 if
 * it is or the folder would not list. A folder that is not there lists as empty on FAT and will not list on HFS+, so
 * then RainbOS is listed: 1 if it has no art. */
int art_file_missing(const char *name);
/* Whether a folder's listing holds a name: 1, 0, or -1 when the folder would not list. */
int file_listed(const char *folder, const char *name);
/* Apple's mkdir: (vol, path, notify) -> 0, -22 when the folder is there (as 0x30008 reads it), or another negative
 * error. Apple calls it with notify 1 before it writes a file into a folder that may be missing (0x30008), and with 0
 * at 0xe73c0. */
#ifdef NATIVE_TEST
int apple_mkdir(int volume, const char *path, int notify);
#else
#define apple_mkdir ((int (*)(int, const char *, int))APPLE_LD(apple_mkdir))
#endif
/* Makes RainbOS\\art if RainbOS lists no art: 0, or the mkdir's negative error. Apple's open does not make a
 * missing folder. */
int art_folder_make(void);

/* Ticket 0205. The core takes Album Art's block from Apple's heap at boot, before Apple's music read-ahead cache
 * takes the heap in 256 KiB blocks, as many as fit beside 2 MiB. Whether the block then costs the heap the cache
 * leaves or costs the cache a block depends on where the free heap falls between two blocks, so on one library it
 * cost FAT32 a cache block and HFS+, whose driver holds about 107 KB more, 88 KB of the heap. Album Art holds the
 * rest of a cache block, its share, from rainbos_init until the cache has filled, so the cache always gives up a
 * block. It is Apple's allocator's, not the core's alloc, so the report counts no heap against Album Art for it. */
#define CACHE_BLOCK_BYTES (256 * 1024)
/* A cache block less a little less than the block, 83,600 bytes in 1.4, so that both make at least a cache block. */
#define CACHE_SHARE_BYTES (CACHE_BLOCK_BYTES - 80 * 1024)
/* Apple's free heap; the core's report reads it. The cache leaves about 2 MiB, and has 29 blocks or more over that
 * before it fills, even with 50,000 tracks (rainbos-4g's docs/research/heap-at-run-time.md). */
#define HEAP_FREE APPLE_LD(apple_heap_free)
#define CACHE_FILLED_BELOW (4 * 1024 * 1024)
#ifdef NATIVE_TEST
void *apple_alloc(u32 bytes, int kind);
void apple_free(void *block);
u32 native_heap_free(void);
#define HEAP_FREE_NOW() native_heap_free()
#else
extern void *apple_alloc(u32 bytes, int kind);
extern void apple_free(void *block);
#define HEAP_FREE_NOW() (*(volatile u32 *)HEAP_FREE)
#endif
/* Gives the share back once the free heap shows the cache has filled; Update Album Art's event hook calls it. */
void cache_share_return(void);

/* covers.bin as album_art.c has it open, fd -1 without it. */
extern int covers_fd;
extern u32 covers_version, covers_entries, covers_pictures, covers_picture_at;
/* What the last covers_open found. */
#define COVERS_OK 0
#define COVERS_ABSENT 1
/* The open or a read failed; it may work at the next try. */
#define COVERS_UNREAD 2
/* A file this version does not know: a newer version, or not covers.bin at all. */
#define COVERS_UNKNOWN 3
extern int covers_state;
/* Set from the moment disk mode unmounts the data volume until the next draw or run opens covers.bin again: no
 * file may be opened meanwhile. */
extern int volume_gone;
/* Apple's HFS+ seek moves to the end of a file whose size is a whole number of allocation blocks, the empty file
 * included, and answers 1, not the position; every other seek answers the position, and one past the end -7
 * (tickets 0201 and 0204). A block is a whole number of 512-byte sectors, so the checks go by sectors. */
#define SECTOR_BYTES 512
/* A file's size, or a negative error; leaves the position anywhere. */
int file_size(int fd);
/* Seeks from the start: 0 once the position is `at`, or -1. */
int seek_to(int fd, u32 at);
/* FNV-1a 64 of a whole file, read through the window; of nothing for a file that is not there. 0, or -1 when a read
 * fails. */
int file_print(const char *path, u32 *hi, u32 *lo);
/* Opens covers.bin and reads its header; first finishes a rewrite cut short. Returns covers_state, and logs why when
 * it is not COVERS_OK. */
int covers_open(void);
void covers_close(void);
void covers_reopen(void);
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
/* The window's file size, read once per window_use. */
u32 window_file_bytes(void);
/* Whether n bytes at offset are inside the window's file, compared by subtraction so offset + n cannot wrap. */
int window_fits(u32 offset, u32 n);
/* n bytes at a file offset, n at most the window: a pointer into the window, or 0 past the end or on an error. */
const u8 *window_get(u32 offset, u32 n);

/* The decoder: a baseline JPEG at `offset` in the window's file, reduced to a 48 x 48 picture. */
#define JPEG_MORE 0
#define JPEG_DONE 1
#define JPEG_BROKEN 2
#define JPEG_PROGRESSIVE 3
#define JPEG_UNSUPPORTED 4
/* More pixels than MAX_PIXELS: refused, so a huge picture never decodes for minutes. */
#define PICTURE_TOO_LARGE 7
/* Four components: CMYK, which the installer reads. */
#define JPEG_CMYK 8
#define MAX_PIXELS (4096u * 4096u)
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
/* The sums for a picture of jpeg_width x jpeg_height at 1 / (1 << shift): a centred square of it, emptied. -1 when
 * the square at that scale is too large for 16-bit sums, more than 768 pixels. */
int sums_start(u32 shift);
/* A row of the picture at the scale: 0 outside the square. Then each pixel of it: x at the scale, and its grey,
 * added to the cells it falls in. */
int sums_row(u32 y);
void sums_add(u32 x, u32 v);

/* The decoders' tables, which share their memory since only one decoder runs at a time. */
#define FAST_BITS 8
struct huff {
    u8 len[1 << FAST_BITS];
    u8 sym[1 << FAST_BITS];
    i32 maxcode[17];
    i32 valoff[17];
    u8 vals[256];
};
/* A canonical Huffman code as inflate reads it: how many codes of each length, then the symbols in code order. */
struct inflate_tables {
    u16 lit_count[16], lit_sym[288], dist_count[16], dist_sym[32];
    u8 lengths[320];
    /* A palette's greys. */
    u8 grey[256];
    /* The literal code by its first 9 bits: length << 9 | symbol, or 0 for a longer code. */
    u16 fast[512];
};
union decoder_tables {
    struct {
        u16 quant[4][64];
        struct huff dc[2], ac[2];
    } jpeg;
    struct inflate_tables png;
};
extern union decoder_tables decoder_tables;

/* The PNG decoder: a PNG at `offset` in the window's file, reduced to a 48 x 48 picture with jpeg_picture. Answers
 * as the JPEG decoder does, or with one of these. */
#define PNG_INTERLACED 5
#define PNG_NO_MEMORY 6
int png_start(u32 offset, u32 end);
int png_step(u32 until);
/* Gives back the memory it borrowed; at the end, or to stop early. */
void png_stop(void);

/* Update Album Art. */
void update_init(const struct rainbos_api *api);

#endif
