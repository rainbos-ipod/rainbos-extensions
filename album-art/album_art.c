/* Album Art: Now Playing shows the playing album's art, 48 x 48 at (4, 39), beside the title, artist and album
 * lines, which move to x 56 to 158. Ticket 0079, on the findings of ticket 0050. With no art for the album, Now
 * Playing keeps its stock layout. An album the installer has not yet seen shows a placeholder in the art's place
 * that says its art is not made yet (ticket 0088).
 *
 * The installer converts the pictures on the computer into RainbOS\art\covers.bin, one picture in the screen's own
 * format per album and artist, keyed by FNV-1a 64 over the album's UTF-16 units, a zero unit and the artist's
 * (installer crate album-art). This reads the playing track's album and artist from Now Playing's string provider,
 * finds the key in the file by binary search, reads the picture and blits it with Apple's copybits after each of the
 * three lines draws, into the bitmap the line drew into. It moves the lines right by their frames. It allocates
 * nothing: every buffer is static. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned long long u64;

extern int apple_current_volume(void);
extern int apple_open(int volume, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_seek(int fd, int offset, int whence);
extern void apple_close(int fd);
extern void apple_copybits(const void *src, const void *dst, const int *src_rect, const int *dst_rect, u32 colour,
                           u32 colour2, u32 mode, const int *clip);

#define COVERS_PATH "RainbOS\\art\\covers.bin"
#define FROM_START (-1)

/* covers.bin, all little-endian: "RBA1", u16 version 2, side 48, rowbytes 12, depth 2, then u32 entry count, entry
 * offset, picture count, picture offset and 0. Entries are 12 bytes, sorted: u64 key, u32 picture index, or NO_ART
 * for an album the installer scanned and found no art for. An album with no entry arrived after the file was made.
 * Version 1 has no NO_ART entries, so there an album with no entry has no art. */
#define HEADER_BYTES 32
#define ENTRY_BYTES 12
#define SIDE 48
#define ROWBYTES 12
#define PICTURE_BYTES (SIDE * ROWBYTES)
#define NO_ART 0xffffffffu

/* What Now Playing shows for the playing album. */
#define SHOW_STOCK 0
#define SHOW_ART 1
#define SHOW_PLACEHOLDER 2

/* Now Playing's lines and its string provider. */
#define TYPE_STR 0x53747220
#define STR_TITLE 0x3320
#define STR_ALBUM 0x3322
#define PROVIDER_ARTIST 0x428
#define PROVIDER_ALBUM 0x628
#define VIEW_STRING 0x1c
#define VIEW_FRAME 0x58
#define VIEW_GC 0x68
#define GC_BITMAP 0x1c
#define GC_X 0x2c
#define GC_Y 0x30
#define BITMAP_BOUNDS 0x10

/* Where the picture goes, and where the lines start beside it and on stock. */
#define ART_TOP 39
#define ART_LEFT 4
#define LEFT_STOCK 2
#define LEFT_ART 56
#define LINES_RIGHT 158

static int fd = -1;
static u32 version, entries, picture_at, pictures;
static u32 provider;
/* The key last looked up, and what its album shows: stock, its art in `picture`, or the placeholder. */
static u32 key_hi, key_lo;
static int looked_up, shows;
/* Apple's copybits reads its source a word at a time, so both sources are word-aligned. */
static unsigned char picture[PICTURE_BYTES] __attribute__((aligned(4)));

/* Art not made yet: a dashed dark grey frame around light grey, a black eighth note and a black refresh arrow, in
 * the screen's format, four pixels a byte, 0 white to 3 black. The README draws it. */
static const unsigned char placeholder[PICTURE_BYTES] __attribute__((aligned(4))) = {
    0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a,
    0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x57, 0xf5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xfd, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xff, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xff, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0xf5, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x7d, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x7d, 0x55, 0x55, 0x55, 0x55, 0x55,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x7d, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x7d, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0xf5, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0xf5, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x57, 0xd7, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x57, 0xdf, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0x55, 0x55, 0x55, 0x5f, 0xff, 0xd5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0xff, 0xff, 0xd5, 0x55, 0x5f, 0xff, 0x55, 0x55, 0x55,
    0xa5, 0x55, 0x57, 0xff, 0xff, 0xd5, 0x55, 0x7f, 0xfd, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x5f, 0xff, 0xff, 0xd5, 0x55, 0xfd, 0x55, 0x55, 0xd5, 0x5a,
    0xa5, 0x55, 0x5f, 0xff, 0xff, 0x55, 0x57, 0xf5, 0x55, 0x57, 0xf5, 0x5a,
    0xa5, 0x55, 0x5f, 0xff, 0xfd, 0x55, 0x57, 0xd5, 0x55, 0x5f, 0xfd, 0x5a,
    0x55, 0x55, 0x5f, 0xff, 0xf5, 0x55, 0x57, 0xd5, 0x55, 0x7f, 0xff, 0x55,
    0x55, 0x55, 0x57, 0xff, 0x55, 0x55, 0x57, 0xd5, 0x55, 0xff, 0xff, 0xd5,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x57, 0xd5, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x57, 0xd5, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x57, 0xd5, 0x55, 0x57, 0xd5, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x57, 0xf5, 0x55, 0x5f, 0xd5, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0xfd, 0x55, 0x7f, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x7f, 0xff, 0xfd, 0x55, 0x55,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5f, 0xff, 0xf5, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0xa5, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x5a,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55,
    0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a,
    0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a, 0xa5, 0xaa, 0x5a,
};
static u32 bitmap[8];
static const struct rainbos_api *rb;
static int logged_error;

static u32 le32(const unsigned char *b) { return b[0] | b[1] << 8 | b[2] << 16 | (u32)b[3] << 24; }
static u32 le16(const unsigned char *b) { return b[0] | b[1] << 8; }

/* FNV-1a, 64-bit, one byte at a time, in two words: the prime is 2^40 + 0x1b3. */
static void fnv(u32 *hi, u32 *lo, u32 byte)
{
    u32 l = *lo ^ byte;
    u64 p = (u64)l * 0x1b3u;
    *hi = *hi * 0x1b3u + (u32)(p >> 32) + (l << 8);
    *lo = (u32)p;
}

static void fnv_units(u32 *hi, u32 *lo, const u16 *units, u32 n)
{
    for (u32 i = 0; i < n; i++) {
        fnv(hi, lo, units[i] & 0xff);
        fnv(hi, lo, units[i] >> 8);
    }
}

static void fail(const char *line)
{
    if (!logged_error) {
        rb->log(line);
        logged_error = 1;
    }
}

static int read_at(u32 offset, void *buf, u32 len)
{
    if (apple_seek(fd, (int)offset, FROM_START) != (int)offset || apple_read(fd, buf, len) != (int)len) {
        fail("album-art: a read of covers.bin failed; that album shows no art");
        return -1;
    }
    return 0;
}

/* Finds the key in the sorted entries and reads its picture: what the album shows. */
static int look_up(u32 hi, u32 lo)
{
    unsigned char e[ENTRY_BYTES];
    u32 first = 0, end = entries;
    while (first < end) {
        u32 mid = first + (end - first) / 2;
        if (read_at(HEADER_BYTES + mid * ENTRY_BYTES, e, sizeof e))
            return SHOW_STOCK;
        u32 mlo = le32(e), mhi = le32(e + 4);
        if (mhi == hi && mlo == lo) {
            u32 index = le32(e + 8);
            if (index == NO_ART || index >= pictures ||
                read_at(picture_at + index * PICTURE_BYTES, picture, PICTURE_BYTES))
                return SHOW_STOCK;
            return SHOW_ART;
        }
        if (mhi < hi || (mhi == hi && mlo < lo))
            first = mid + 1;
        else
            end = mid;
    }
    return version >= 2 ? SHOW_PLACEHOLDER : SHOW_STOCK;
}

/* Brings `shows` up to date with the playing track. */
static void update(void)
{
    const u16 *album = (const u16 *)(provider + PROVIDER_ALBUM);
    const u16 *artist = (const u16 *)(provider + PROVIDER_ARTIST);
    if (!album[0]) {
        looked_up = 0;
        shows = SHOW_STOCK;
        return;
    }
    u32 hi = 0xcbf29ce4, lo = 0x84222325;
    fnv_units(&hi, &lo, album + 1, album[0]);
    fnv(&hi, &lo, 0);
    fnv(&hi, &lo, 0);
    fnv_units(&hi, &lo, artist + 1, artist[0]);
    if (looked_up && hi == key_hi && lo == key_lo)
        return;
    key_hi = hi;
    key_lo = lo;
    looked_up = 1;
    shows = look_up(hi, lo);
    bitmap[0] = (u32)(shows == SHOW_PLACEHOLDER ? placeholder : picture);
}

/* The view is one of Now Playing's three lines, in the frame Apple gave it or the one this gives it. */
static int is_line(u32 view)
{
    u32 id = *(volatile u16 *)(view + VIEW_STRING);
    const int *frame = (const int *)(view + VIEW_FRAME);
    return id >= STR_TITLE && id <= STR_ALBUM && frame[3] == LINES_RIGHT &&
           (frame[1] == LEFT_STOCK || frame[1] == LEFT_ART);
}

void on_np_string(u32 *r)
{
    if (r[1] == TYPE_STR && r[2] >= STR_TITLE && r[2] <= STR_ALBUM)
        provider = r[0];
}

/* Before a line draws, before Apple clips it to its frame: moves its left edge beside the picture or placeholder, or
 * back. Apple centres, truncates and clips the text in the frame, so the text follows. The frame stays where this
 * puts it, so that a long title's scrolling, which redraws the title's frame alone, never erases the picture. */
void on_view_draw(u32 *r)
{
    u32 view = r[0];
    if (fd < 0 || !provider || !is_line(view))
        return;
    update();
    ((int *)(view + VIEW_FRAME))[1] = shows != SHOW_STOCK ? LEFT_ART : LEFT_STOCK;
}

/* After a line draws its text: draws the picture or placeholder into the bitmap the line drew into. When the track
 * changes, Apple erases the three lines' container and redraws all three, so the picture is drawn after each. */
void on_text_drawn(u32 *r)
{
    u32 view = r[4];
    if (fd < 0 || shows == SHOW_STOCK || !is_line(view))
        return;
    const int *frame = (const int *)(view + VIEW_FRAME);
    u32 gc = view + VIEW_GC;
    u32 dst = *(volatile u32 *)(gc + GC_BITMAP) + 4;
    /* The line drew with its origin at its frame's top left. */
    int x = ART_LEFT - frame[1] + *(volatile int *)(gc + GC_X);
    int y = ART_TOP - frame[0] + *(volatile int *)(gc + GC_Y);
    int src_rect[4] = {0, 0, SIDE, SIDE};
    int dst_rect[4] = {y, x, y + SIDE, x + SIDE};
    apple_copybits(bitmap, (const void *)dst, src_rect, dst_rect, 0xffffffff, 0, 0, (const int *)(dst + BITMAP_BOUNDS));
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned char h[HEADER_BYTES];
    rb = api;
    fd = apple_open(apple_current_volume(), COVERS_PATH, 1);
    if (fd < 0) {
        api->log("album-art: no RainbOS\\art\\covers.bin; Now Playing shows no art");
        return;
    }
    if (apple_read(fd, h, sizeof h) != sizeof h || le32(h) != 0x31414252 || le16(h + 4) < 1 || le16(h + 4) > 2 ||
        le16(h + 6) != SIDE || le16(h + 8) != ROWBYTES || le16(h + 10) != 2 || le32(h + 16) != HEADER_BYTES) {
        api->log("album-art: covers.bin is not a version 1 or 2 file of 48-pixel pictures; Now Playing shows no art");
        apple_close(fd);
        fd = -1;
        return;
    }
    version = le16(h + 4);
    entries = le32(h + 12);
    pictures = le32(h + 20);
    picture_at = le32(h + 24);
    bitmap[0] = (u32)picture;
    bitmap[1] = ROWBYTES;
    bitmap[2] = 2;
    bitmap[3] = 1;
    bitmap[6] = SIDE;
    bitmap[7] = SIDE;
    /* Check the seek before relying on it: back to the start, the magic again. */
    if (read_at(0, h, 4) || le32(h) != 0x31414252) {
        api->log("album-art: seeking in covers.bin does not work; Now Playing shows no art");
        apple_close(fd);
        fd = -1;
        return;
    }
    api->log("album-art: Now Playing shows art from covers.bin");
}
