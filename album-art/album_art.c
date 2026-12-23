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
 * nothing: every buffer is static.
 *
 * Update Album Art, in update.c with its decoder in jpeg.c, makes the art for albums synced since on the player
 * (ticket 0089). This file also holds what the parts share: covers.bin's opening and search, and the file window. */

#include "album_art.h"

extern void apple_copybits(const void *src, const void *dst, const int *src_rect, const int *dst_rect, u32 colour,
                           u32 colour2, u32 mode, const int *clip);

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

int covers_fd = -1, covers_state = COVERS_ABSENT, volume_gone;
u32 covers_version, covers_entries, covers_picture_at, covers_pictures;
static u32 provider;
/* The key last looked up, and what its album shows: stock, its art in `picture`, or the placeholder. */
static u32 key_hi, key_lo;
static int looked_up, shows;
/* Disk mode closed covers.bin; Now Playing opens it again at its next draw. */
static int closed_for_disk_mode;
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
const struct rainbos_api *rb;
static int logged_error;

u32 le32(const u8 *b) { return b[0] | b[1] << 8 | b[2] << 16 | (u32)b[3] << 24; }
u32 le16(const u8 *b) { return b[0] | b[1] << 8; }

void put_le32(u8 *b, u32 v)
{
    b[0] = (u8)v;
    b[1] = (u8)(v >> 8);
    b[2] = (u8)(v >> 16);
    b[3] = (u8)(v >> 24);
}

u32 udiv(u32 a, u32 b)
{
    u32 q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = r << 1 | ((a >> i) & 1);
        if (r >= b) {
            r -= b;
            q |= 1u << i;
        }
    }
    return q;
}

u8 window[WINDOW_BYTES] __attribute__((aligned(4)));
u32 window_at, window_len;
static int window_fd = -1;
/* The window's file size, read once per window_use: a read is checked against it before it is made. */
static u32 window_bytes;
static int window_bytes_known;

void window_use(int fd)
{
    window_fd = fd;
    window_len = 0;
    window_bytes_known = 0;
}

static u32 window_file_bytes(void)
{
    if (!window_bytes_known) {
        int size = window_fd < 0 ? -1 : file_size(window_fd);
        window_bytes = size < 0 ? 0 : (u32)size;
        window_bytes_known = 1;
    }
    return window_bytes;
}

/* Whether n bytes at offset are inside the file, compared by subtraction so a wrapped offset + n cannot fit. */
int window_fits(u32 offset, u32 n)
{
    u32 size = window_file_bytes();
    return n <= size && offset <= size - n;
}

const u8 *window_get(u32 offset, u32 n)
{
    if (n > WINDOW_BYTES)
        return 0;
    /* Inside the window: n against the bytes left, by subtraction, so offset + n cannot wrap. */
    if (offset >= window_at && offset - window_at <= window_len) {
        u32 left = window_len - (offset - window_at);
        if (n <= left)
            return window + (offset - window_at);
    }
    /* Not inside the window: an offset or length outside the file is refused before the seek. */
    if (!window_fits(offset, n))
        return 0;
    window_len = 0;
    window_at = offset;
    if (apple_seek(window_fd, (int)offset, FROM_START) != (int)offset)
        return 0;
    int got = apple_read(window_fd, window, WINDOW_BYTES);
    if (got <= 0)
        return 0;
    window_len = (u32)got;
    if (n > window_len)
        return 0;
    return window;
}

/* FNV-1a, 64-bit, one byte at a time, in two words: the prime is 2^40 + 0x1b3. */
void fnv(u32 *hi, u32 *lo, u32 byte)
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

COLD static int read_at(u32 offset, void *buf, u32 len)
{
    if (apple_seek(covers_fd, (int)offset, FROM_START) != (int)offset || apple_read(covers_fd, buf, len) != (int)len) {
        fail("album-art: a read of covers.bin failed; that album shows no art");
        return -1;
    }
    return 0;
}

int covers_find(u32 hi, u32 lo, u32 *index)
{
    u8 e[ENTRY_BYTES];
    u32 first = 0, end = covers_entries;
    while (first < end) {
        u32 mid = first + (end - first) / 2;
        if (read_at(HEADER_BYTES + mid * ENTRY_BYTES, e, sizeof e))
            return -1;
        u32 mlo = le32(e), mhi = le32(e + 4);
        if (mhi == hi && mlo == lo) {
            *index = le32(e + 8);
            return 1;
        }
        if (mhi < hi || (mhi == hi && mlo < lo))
            first = mid + 1;
        else
            end = mid;
    }
    return 0;
}

/* Finds the key and reads its picture: what the album shows. */
static int look_up(u32 hi, u32 lo)
{
    u32 index;
    int found = covers_find(hi, lo, &index);
    if (found < 0)
        return SHOW_STOCK;
    if (found)
        return index != NO_ART && index < covers_pictures &&
                       !read_at(covers_picture_at + index * PICTURE_BYTES, picture, PICTURE_BYTES)
                   ? SHOW_ART
                   : SHOW_STOCK;
    return covers_version >= 2 ? SHOW_PLACEHOLDER : SHOW_STOCK;
}

void covers_changed(void)
{
    looked_up = 0;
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
    if (!provider || !is_line(view))
        return;
    covers_reopen();
    if (covers_fd < 0)
        return;
    update();
    ((int *)(view + VIEW_FRAME))[1] = shows != SHOW_STOCK ? LEFT_ART : LEFT_STOCK;
}

/* After a line draws its text: draws the picture or placeholder into the bitmap the line drew into. When the track
 * changes, Apple erases the three lines' container and redraws all three, so the picture is drawn after each. */
void on_text_drawn(u32 *r)
{
    u32 view = r[4];
    if (covers_fd < 0 || shows == SHOW_STOCK || !is_line(view))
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

/* Disk mode waits for every file on the data volume to close before the computer sees the disk, so a covers.bin
 * kept open stopped a normal USB connection from mounting (ticket 0117). The core calls this as disk mode is about
 * to unmount (on_unmount, ticket 0125), in the interface task, the one Now Playing and Update Album Art run in. The
 * computer may replace the file, so Now Playing opens it again, whichever it is then, the next time it draws. */
static void on_unmount(void)
{
    volume_gone = 1;
    if (covers_fd >= 0) {
        covers_close();
        closed_for_disk_mode = 1;
    }
}

/* Opens covers.bin again if the unmount closed it, before anything reads it: Now Playing's next draw, or Update Album
 * Art's next run, which would otherwise find every album new. */
void covers_reopen(void)
{
    volume_gone = 0;
    if (closed_for_disk_mode) {
        closed_for_disk_mode = 0;
        covers_open();
    }
}

int file_listed(const char *folder, const char *name)
{
    char found[64];
    int dir = apple_opendir(apple_current_volume(), folder, 0, 0, 0), seen = 0;
    if (dir < 0)
        return -1;
    while (apple_readdir(dir, found, sizeof found) >= 0) {
        u32 i = 0;
        while (name[i] && (found[i] | 0x20) == (name[i] | 0x20))
            i++;
        seen |= !name[i] && !found[i];
    }
    apple_closedir(dir);
    return seen;
}

int art_file_missing(const char *name)
{
    int listed = file_listed("RainbOS\\art", name);
    if (listed < 0)
        return file_listed("RainbOS", "art") == 0;
    return listed == 0;
}

int art_folder_make(void)
{
    if (file_listed("RainbOS", "art") != 0)
        return 0;
    int made = apple_mkdir(apple_current_volume(), "RainbOS\\art", 0);
    rb->log(made == 0 ? "album-art: made RainbOS\\art" : "album-art: could not make RainbOS\\art");
    return made;
}

int seek_to(int fd, u32 at)
{
    int to = apple_seek(fd, (int)at, FROM_START);
    return to == (int)at || (to == 1 && at % SECTOR_BYTES == 0) ? 0 : -1;
}

/* Where a seek to n sectors lands: -1 short of the end, 0 at it, 1 past it, or 2 for an answer HFS+ never gives. */
static int sectors_vs_end(int fd, u32 n)
{
    int to = apple_seek(fd, (int)(n * SECTOR_BYTES), FROM_START);
    return to == (int)(n * SECTOR_BYTES) ? -1 : to == 1 ? 0 : to < 0 ? 1 : 2;
}

int file_size(int fd)
{
    u32 byte, below, above;
    int size = apple_seek(fd, 0, FROM_END), at;
    if (size != 1)
        return size;
    /* 1 byte long, or on HFS+ empty or a whole number of blocks. Empty answers 1 at 0; 1 byte will not read at 1. */
    if (apple_seek(fd, 0, FROM_START) == 1)
        return 0;
    if (apple_seek(fd, 1, FROM_START) != 1 || apple_read(fd, &byte, 1) != 1)
        return 1;
    /* Whole blocks: double the sectors until past the end, then halve the gap down to the sector that is the end. */
    for (below = 0, above = 1; (at = sectors_vs_end(fd, above)) < 0; below = above, above *= 2)
        if (above >= 0x200000u)
            return -1;
    while (at == 1 && above - below > 1) {
        u32 mid = below + (above - below) / 2;
        int m = sectors_vs_end(fd, mid);
        if (m < 0) {
            below = mid;
        } else {
            above = mid;
            at = m;
        }
    }
    return at == 0 ? (int)(above * SECTOR_BYTES) : -1;
}

int file_print(const char *path, u32 *hi, u32 *lo)
{
    int f = apple_open(apple_current_volume(), path, READ), size, ok = 0;
    *hi = FNV_HI;
    *lo = FNV_LO;
    if (f < 0)
        return art_file_missing(path + sizeof "RainbOS\\art") ? 0 : -1;
    size = file_size(f);
    if (size >= 0) {
        window_use(f);
        ok = 1;
        for (u32 at = 0; at < (u32)size && ok;) {
            u32 n = (u32)size - at < WINDOW_BYTES / 2 ? (u32)size - at : WINDOW_BYTES / 2;
            const u8 *p = window_get(at, n);
            if (!p)
                ok = 0;
            for (u32 i = 0; ok && i < n; i++)
                fnv(hi, lo, p[i]);
            at += n;
        }
        window_use(-1);
    }
    apple_close(f);
    return ok ? 0 : -1;
}

/* Whether covers.new was made from covers.bin as it is now, by the print Update Album Art kept: 1, 0 if not or if
 * there is no print, or -1 when a file would not read, which may pass. */
COLD static int new_is_current(void)
{
    u32 hi, lo;
    u8 b[8];
    int f = apple_open(apple_current_volume(), BASE_PATH, READ), got;
    if (f < 0)
        return art_file_missing("covers.base") ? 0 : -1;
    got = apple_read(f, b, sizeof b);
    apple_close(f);
    if (got != sizeof b)
        return 0;
    if (file_print(COVERS_PATH, &hi, &lo))
        return -1;
    return le32(b) == hi && le32(b + 4) == lo;
}

COLD static void empty(const char *path)
{
    int f = apple_open(apple_current_volume(), path, WRITE);
    if (f >= 0)
        apple_close(f);
}

/* A covers.bin whose size is what its header says: 1, 0 for one that is not, or -1 when it would not open. */
COLD static int complete(const char *path)
{
    u8 h[HEADER_BYTES];
    int f = apple_open(apple_current_volume(), path, READ), ok = 0;
    if (f < 0)
        return -1;
    if (apple_read(f, h, sizeof h) == sizeof h && le32(h) == MAGIC && le16(h + 6) == SIDE) {
        int size = file_size(f);
        ok = size >= HEADER_BYTES && (u32)size == le32(h + 24) + le32(h + 20) * PICTURE_BYTES;
    }
    apple_close(f);
    return ok;
}

/* Copies one file over another through the window. Apple's read past the end returns an error, not 0, so the copy
 * counts the bytes against the size. */
COLD static int copy_file(const char *from, const char *to)
{
    int vol = apple_current_volume(), in = apple_open(vol, from, READ), out, got;
    if (in < 0)
        return -1;
    int size = file_size(in), copied = 0;
    out = size > 0 && apple_seek(in, 0, FROM_START) == 0 ? apple_open(vol, to, WRITE) : -1;
    if (out < 0) {
        apple_close(in);
        return -1;
    }
    window_use(-1);
    while (copied < size && (got = apple_read(in, window, WINDOW_BYTES)) > 0 &&
           apple_write(out, window, (u32)got) == got)
        copied += got;
    apple_close(in);
    apple_close(out);
    return copied == size ? 0 : -1;
}

void covers_close(void)
{
    if (covers_fd >= 0)
        apple_close(covers_fd);
    covers_fd = -1;
    looked_up = 0;
}

/* Logs why covers.bin is not open and notes what was found. */
COLD static int not_open(int state, const char *why)
{
    char line[120];
    covers_close();
    covers_state = state;
    covers_entries = covers_pictures = 0;
    if (why) {
        u32 o = 0;
        for (const char *t = "album-art: "; *t; t++)
            line[o++] = *t;
        for (; *why && o + 1 < sizeof line; why++)
            line[o++] = *why;
        line[o] = 0;
        rb->log(line);
    }
    return state;
}

int covers_open(void)
{
    u8 h[HEADER_BYTES];
    covers_close();
    if (volume_gone)
        return not_open(COVERS_UNREAD, 0);
    /* Update Album Art writes covers.new whole, then copies it over covers.bin, then empties it. A whole covers.new
     * means the copy did not finish; it is finished only if covers.bin is still the file covers.new was made from,
     * not one the installer wrote since (ticket 0154). */
    if (complete(NEW_PATH) == 1) {
        int current = new_is_current();
        /* A covers.bin that is not whole is one a copy left partway: covers.new is the only whole art. */
        if (current == 0 && complete(COVERS_PATH) == 0)
            current = 1;
        if (current < 0) {
            rb->log("album-art: could not check covers.new against covers.bin; left both for now");
        } else if (!current) {
            empty(NEW_PATH);
            rb->log("album-art: covers.new was made from another covers.bin; left covers.bin as it is");
        } else if (copy_file(NEW_PATH, COVERS_PATH) == 0) {
            empty(NEW_PATH);
            rb->log("album-art: finished copying covers.new over covers.bin");
        } else {
            rb->log("album-art: could not copy covers.new over covers.bin");
            if (complete(COVERS_PATH) != 1)
                return not_open(COVERS_UNREAD, "covers.bin is not whole; the next open copies covers.new again");
        }
    }
    covers_fd = apple_open(apple_current_volume(), COVERS_PATH, READ);
    if (covers_fd < 0 && art_file_missing("covers.bin"))
        return not_open(COVERS_ABSENT, "no RainbOS\\art\\covers.bin; Now Playing shows no art");
    if (covers_fd < 0) {
        static char why[] = "could not open covers.bin, error -00; Now Playing shows no art until it opens";
        u32 e = (u32)-covers_fd, tens = udiv(e, 10);
        why[34] = (char)('0' + tens - udiv(tens, 10) * 10);
        why[35] = (char)('0' + e - tens * 10);
        return not_open(COVERS_UNREAD, why);
    }
    if (apple_read(covers_fd, h, sizeof h) != sizeof h)
        return not_open(COVERS_UNREAD, "could not read covers.bin; Now Playing shows no art until it opens");
    if (le32(h) != MAGIC || le16(h + 4) < 1 || le16(h + 4) > VERSION || le16(h + 6) != SIDE ||
        le16(h + 8) != ROWBYTES || le16(h + 10) != 2 || le32(h + 16) != HEADER_BYTES)
        return not_open(COVERS_UNKNOWN,
                        "covers.bin is not a version 1 or 2 file of 48-pixel pictures; Now Playing shows no art");
    covers_version = le16(h + 4);
    covers_entries = le32(h + 12);
    covers_pictures = le32(h + 20);
    covers_picture_at = le32(h + 24);
    /* Check the seek before relying on it: back to the start, the magic again. */
    if (read_at(0, h, 4) || le32(h) != MAGIC)
        return not_open(COVERS_UNREAD, "seeking in covers.bin does not work; Now Playing shows no art");
    logged_error = 0;
    covers_state = COVERS_OK;
    return COVERS_OK;
}

static void *cache_share;

void cache_share_return(void)
{
    if (!cache_share || HEAP_FREE_NOW() >= CACHE_FILLED_BELOW)
        return;
    apple_free(cache_share);
    cache_share = 0;
    rb->log("album-art: gave back its share of a cache block, held until the read-ahead cache filled");
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
    cache_share = apple_alloc(CACHE_SHARE_BYTES, 2);
    bitmap[0] = (u32)picture;
    bitmap[1] = ROWBYTES;
    bitmap[2] = 2;
    bitmap[3] = 1;
    bitmap[6] = SIDE;
    bitmap[7] = SIDE;
    if (covers_open() == 0)
        api->log("album-art: Now Playing shows art from covers.bin");
    api->on_unmount(on_unmount);
    update_init(api);
}
