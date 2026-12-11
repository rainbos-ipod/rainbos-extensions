/* A small PNG decoder for Update Album Art, written from RFC 1950, RFC 1951 and the PNG specification. It inflates
 * the image data a byte at a time, undoes each row's filter in place over the row above, and adds each pixel's grey
 * to jpeg.c's 48 x 48 sums, so it never holds the image: a picture wider than 768 pixels adds each pixel at 1/2,
 * 1/4 or 1/8 of its grey to the pixel it falls in at that scale, which keeps the sums within 16 bits.
 *
 * Colour types 0, 2, 3, 4 and 6 at 8 bits, and 16 by their high bytes; grey and palettes at 1, 2 and 4 bits too
 * (ticket 0156). Transparency, an alpha channel or a palette's
 * tRNS, is put on white, as the installer puts it (ticket 0155). Interlaced files are refused so the caller can
 * count them.
 *
 * Inflate needs the last 32 KiB it wrote, or what the stream's header declares, and undoing the filters needs the
 * row above. Those are borrowed from Apple's heap through the core's alloc, which counts them against the
 * extension in the core's report, while a PNG decodes and given back after; everything else is static, the code
 * tables in the memory jpeg.c's tables use when a JPEG decodes. */

#include "album_art.h"

#define T decoder_tables.png
#define IDAT 0x49444154u
#define PLTE 0x504c5445u
#define TRNS 0x74524e53u
/* The widest row it takes, RGBA at 16 bits 6,144 pixels wide: wider is refused rather than borrowed. */
#define MAX_ROW (6144 * 8)

enum { BLOCK_HEADER, STORED, CODES };

/* All of the decoder's state in one place, which the compiler reaches from one address. */
static struct {
    /* The byte reader over the IDAT chunks' data: the next byte's offset, what is left of its chunk. */
    u32 pos, end_pos, chunk_left;
    u32 bitbuf, bitcnt, past_end;
    int broken;
    /* Inflate: the borrowed memory, its window, a power of two, and how much it has written; the block being
     * read. */
    u8 *memory, *ring, *up;
    u32 mask, written, mode, last, stored_left, copy_left, dist;
    /* The rows: bytes a row and a pixel, bytes a sample, the colour type, the row being read and the scale's
     * shift. */
    u32 rowbytes, bpp, sample_bytes, colour, row, shift, depth, width;
} S;

COLD static u32 be32(const u8 *b)
{
    return (u32)b[0] << 24 | (u32)b[1] << 16 | (u32)b[2] << 8 | b[3];
}

/* A grey at an alpha, on white: 255 - (255 - g) * a / 255, rounded. */
static u32 on_white(u32 g, u32 a)
{
    u32 x = (255 - g) * a + 128;
    return 255 - ((x + (x >> 8)) >> 8);
}

/* The next byte of image data where the window does not hold it, stepping from one IDAT chunk to the next; -1 at
 * the end. */
COLD static int next_byte_slow(void)
{
    while (!S.chunk_left) {
        /* The chunk's CRC, then the next chunk's length and type. */
        const u8 *h = S.pos + 12 <= S.end_pos ? window_get(S.pos, 12) : 0;
        if (!h || be32(h + 8) != IDAT)
            return -1;
        S.chunk_left = be32(h + 4);
        S.pos += 12;
    }
    const u8 *p = S.pos < S.end_pos ? window_get(S.pos, 1) : 0;
    if (!p)
        return -1;
    S.chunk_left--;
    S.pos++;
    return *p;
}

static int next_byte(void)
{
    if (S.chunk_left && S.pos - window_at < window_len) {
        S.chunk_left--;
        return window[S.pos++ - window_at];
    }
    return next_byte_slow();
}

/* At least 25 bits waiting. Past the image data it feeds zeros: a whole stream never needs them, since the
 * Adler-32 follows it, so more than four zero bytes mark it broken. */
static void fill(void)
{
    while (S.bitcnt <= 24) {
        int b = next_byte();
        if (b < 0) {
            if (++S.past_end > 4)
                S.broken = 1;
            b = 0;
        }
        S.bitbuf |= (u32)b << S.bitcnt;
        S.bitcnt += 8;
    }
}

/* n bits, the first in the lowest, n at most 16. */
__attribute__((noinline)) static u32 bits(u32 n)
{
    if (S.bitcnt < n)
        fill();
    u32 v = S.bitbuf & ((1u << n) - 1);
    S.bitbuf >>= n;
    S.bitcnt -= n;
    return v;
}

/* A symbol of a canonical code, its first bit the code's top: from the literal code's table of its first FAST bits
 * when the code is that short, else a bit at a time. */
#define FAST 9
static u32 decode(const u16 *count, const u16 *sym, int lit)
{
    if (S.bitcnt < 16)
        fill();
    u32 f = lit ? T.fast[S.bitbuf & ((1 << FAST) - 1)] : 0;
    if (f) {
        S.bitbuf >>= f >> FAST;
        S.bitcnt -= f >> FAST;
        return f & ((1 << FAST) - 1);
    }
    i32 code = 0, first = 0, index = 0;
    u32 b = S.bitbuf;
    for (u32 len = 1; len < 16; len++, b >>= 1) {
        code |= (i32)(b & 1);
        i32 c = count[len];
        if (code - c < first) {
            S.bitbuf >>= len;
            S.bitcnt -= len;
            return sym[index + code - first];
        }
        index += c;
        first = (first + c) << 1;
        code <<= 1;
    }
    S.broken = 1;
    return 0;
}

COLD static void build(u16 *count, u16 *sym, const u8 *len, u32 n)
{
    u16 offs[16];
    for (u32 i = 0; i < 16; i++)
        count[i] = 0;
    for (u32 s = 0; s < n; s++) {
        if (len[s] > 15) {
            S.broken = 1;
            return;
        }
        count[len[s]]++;
    }
    offs[1] = 0;
    for (u32 l = 1; l < 15; l++)
        offs[l + 1] = offs[l] + count[l];
    for (u32 s = 0; s < n; s++)
        if (len[s])
            sym[offs[len[s]]++] = (u16)s;
    if (count != T.lit_count)
        return;
    /* The literal code's table: each code of FAST bits or fewer, its bits in the order they arrive, at every entry
     * it begins, as its length and symbol. */
    for (u32 i = 0; i < 1 << FAST; i++)
        T.fast[i] = 0;
    for (u32 l = 1, code = 0, k = 0; l <= FAST; l++, code <<= 1)
        for (u32 i = 0; i < count[l]; i++, code++, k++) {
            u32 r = 0;
            for (u32 b = 0; b < l; b++)
                r |= (code >> b & 1) << (l - 1 - b);
            for (; r < 1 << FAST; r += 1u << l)
                T.fast[r] = (u16)(l << FAST | sym[k]);
        }
}

COLD static void fixed_codes(void)
{
    u8 *l = T.lengths;
    for (u32 i = 0; i < 288; i++)
        l[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
    build(T.lit_count, T.lit_sym, l, 288);
    for (u32 i = 0; i < 30; i++)
        l[i] = 5;
    build(T.dist_count, T.dist_sym, l, 30);
}

COLD static void dynamic_codes(void)
{
    static const u8 order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    u8 *l = T.lengths;
    u32 nlit = bits(5) + 257, ndist = bits(5) + 1, ncode = bits(4) + 4;
    for (u32 i = 0; i < 19; i++)
        l[i] = 0;
    for (u32 i = 0; i < ncode; i++)
        l[order[i]] = (u8)bits(3);
    /* The code lengths' own code, in the literal table until the literals' lengths are read. */
    build(T.lit_count, T.lit_sym, l, 19);
    for (u32 i = 0; i < nlit + ndist && !S.broken;) {
        u32 s = decode(T.lit_count, T.lit_sym, 1), v = 0, rep;
        if (s < 16) {
            l[i++] = (u8)s;
            continue;
        }
        if (s == 16) {
            if (!i)
                S.broken = 1;
            v = i ? l[i - 1] : 0;
            rep = 3 + bits(2);
        } else {
            rep = s == 17 ? 3 + bits(3) : 11 + bits(7);
        }
        if (i + rep > nlit + ndist)
            S.broken = 1;
        while (rep-- && !S.broken)
            l[i++] = (u8)v;
    }
    if (nlit > 286 || ndist > 30)
        S.broken = 1;
    /* Lengths that broke off leave the rest of T.lengths as another decoder left it. */
    if (S.broken)
        return;
    build(T.lit_count, T.lit_sym, l, nlit);
    build(T.dist_count, T.dist_sym, l + nlit, ndist);
}

/* The next byte inflate writes, also kept in the window; -1 at the stream's end or when it is broken. */
static int inflate_byte(void)
{
    u32 b;
    for (;;) {
        if (S.broken)
            return -1;
        if (S.copy_left) {
            S.copy_left--;
            b = S.ring[(S.written - S.dist) & S.mask];
            break;
        }
        if (S.mode == STORED) {
            if (S.stored_left) {
                S.stored_left--;
                b = bits(8);
                break;
            }
            S.mode = BLOCK_HEADER;
        } else if (S.mode == CODES) {
            u32 s = decode(T.lit_count, T.lit_sym, 1);
            if (s < 256) {
                b = s;
                break;
            }
            if (s == 256) {
                S.mode = BLOCK_HEADER;
                continue;
            }
            /* A length, 3 to 258, and a distance, 1 to 32,768, each a base and extra bits. */
            s -= 257;
            if (s >= 29)
                return -1;
            u32 e = s < 8 ? 0 : (s >> 2) - 1;
            S.copy_left = s == 28 ? 258 : s < 8 ? 3 + s : ((4 + (s & 3)) << e) + 3 + bits(e);
            s = decode(T.dist_count, T.dist_sym, 0);
            if (s >= 30)
                return -1;
            e = s < 4 ? 0 : (s >> 1) - 1;
            S.dist = s < 4 ? 1 + s : ((2 + (s & 1)) << e) + 1 + bits(e);
            if (S.dist > S.written || S.dist > S.mask + 1)
                S.broken = 1;
        } else {
            if (S.last)
                return -1;
            S.last = bits(1);
            u32 type = bits(2);
            if (type == 0) {
                bits(S.bitcnt & 7);
                S.stored_left = bits(16);
                if (S.stored_left != (~bits(16) & 0xffff))
                    return -1;
                S.mode = STORED;
            } else if (type == 1) {
                fixed_codes();
                S.mode = CODES;
            } else if (type == 2) {
                dynamic_codes();
                S.mode = CODES;
            } else {
                return -1;
            }
        }
    }
    S.ring[S.written++ & S.mask] = (u8)b;
    return (int)b;
}

void png_stop(void)
{
    if (S.memory)
        rb->free(S.memory);
    S.memory = 0;
}

int png_start(u32 offset, u32 end)
{
    static const u8 head[16] = {0x89, 'P', 'N', 'G', 13, 10, 26, 10, 0, 0, 0, 13, 'I', 'H', 'D', 'R'};
    png_stop();
    u32 *z = (u32 *)&S;
    for (u32 i = 0; i < sizeof S / 4; i++)
        z[i] = 0;
    /* The signature, then IHDR: width, height, bit depth, colour type, compression, filter, interlace. */
    const u8 *h = window_get(offset, 33);
    if (!h)
        return JPEG_BROKEN;
    for (u32 i = 0; i < 16; i++)
        if (h[i] != head[i])
            return JPEG_BROKEN;
    u32 width = be32(h + 16), height = be32(h + 20), depth = h[24];
    S.colour = h[25];
    if (h[26] || h[27] || S.colour > 6 || S.colour == 1 || S.colour == 5 || !width || !height)
        return JPEG_BROKEN;
    if (h[28])
        return PNG_INTERLACED;
    int low = depth == 1 || depth == 2 || depth == 4;
    if ((depth != 8 && depth != 16 && !(low && (S.colour == 0 || S.colour == 3))) || (S.colour == 3 && depth == 16) ||
        width > 0xffff || height > 0xffff)
        return JPEG_UNSUPPORTED;
    S.depth = depth;
    S.width = width;
    S.sample_bytes = low ? 1 : depth >> 3;
    S.bpp = (S.colour == 2 ? 3 : S.colour == 4 ? 2 : S.colour == 6 ? 4 : 1) * S.sample_bytes;
    S.rowbytes = low ? (width * depth + 7) >> 3 : width * S.bpp;
    if (S.rowbytes > MAX_ROW)
        return JPEG_UNSUPPORTED;
    if (width * height > MAX_PIXELS)
        return PICTURE_TOO_LARGE;
    jpeg_width = width;
    jpeg_height = height;
    u32 side = width < height ? width : height;
    for (S.shift = 0; (side >> S.shift) > 16 * SIDE; S.shift++)
        ;
    if (S.shift > 3 || sums_start(S.shift))
        return JPEG_UNSUPPORTED;

    /* The chunks up to the first IDAT: the palette's greys, Rec. 709 as the converter weighs them. */
    int palette = 0;
    S.pos = offset + 33;
    S.end_pos = end;
    for (;;) {
        const u8 *c = S.pos + 8 <= end ? window_get(S.pos, 8) : 0;
        if (!c)
            return JPEG_BROKEN;
        u32 len = be32(c), type = be32(c + 4);
        if (type == IDAT) {
            S.chunk_left = len;
            S.pos += 8;
            break;
        }
        if (type == PLTE) {
            if (len % 3 || len > 768)
                return JPEG_BROKEN;
            for (u32 i = 0; i < len / 3; i++) {
                const u8 *p = window_get(S.pos + 8 + 3 * i, 3);
                if (!p)
                    return JPEG_BROKEN;
                T.grey[i] = (u8)((54 * p[0] + 183 * p[1] + 19 * p[2] + 128) >> 8);
            }
            palette = 1;
        }
        if (type == TRNS && S.colour == 3 && palette) {
            for (u32 i = 0; i < len && i < 256; i++) {
                const u8 *a = window_get(S.pos + 8 + i, 1);
                if (!a)
                    return JPEG_BROKEN;
                T.grey[i] = (u8)on_white(T.grey[i], *a);
            }
        }
        if (len > end - S.pos)
            return JPEG_BROKEN;
        S.pos += 12 + len;
    }
    if (S.colour == 3 && !palette)
        return JPEG_BROKEN;

    /* The zlib header: deflate, no preset dictionary, and the window it declares, which is all it needs, or less
     * when the whole image data is smaller. */
    int cmf = next_byte(), flg = next_byte();
    if (flg < 0 || (cmf & 15) != 8 || (cmf >> 4) > 7 || flg & 0x20)
        return JPEG_BROKEN;
    u32 window_bytes = 256u << (cmf >> 4), total = height * (S.rowbytes + 1);
    while (window_bytes > 256 && window_bytes / 2 >= total)
        window_bytes /= 2;
    S.memory = rb->alloc(window_bytes + S.rowbytes);
    if (!S.memory)
        return PNG_NO_MEMORY;
    S.ring = S.memory;
    S.up = S.memory + window_bytes;
    S.mask = window_bytes - 1;
    for (u32 i = 0; i < S.rowbytes; i++)
        S.up[i] = 0;
    return JPEG_MORE;
}

static u32 paeth(u32 a, u32 b, u32 c)
{
    i32 p = (i32)(a + b - c), pa = p - (i32)a, pb = p - (i32)b, pc = p - (i32)c;
    pa = pa < 0 ? -pa : pa;
    pb = pb < 0 ? -pb : pb;
    pc = pc < 0 ? -pc : pc;
    return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}

int png_step(u32 until)
{
    while (S.row < jpeg_height) {
        int filter = inflate_byte();
        if (filter < 0 || filter > 4)
            return JPEG_BROKEN;
        int in = sums_row(S.row >> S.shift);
        /* At 1/2, 1/4 or 1/8 each pixel adds its share of its grey; what the shift drops goes to the next pixel, so
         * the picture is not made darker (ticket 0155). */
        u32 carry = 0;
        /* The row above, left of this byte, as it was before this row replaced it: one pixel's worth. */
        u8 above_left[8];
        for (u32 i = 0, j = 0, x = 0; i < S.rowbytes; i++) {
            int r = inflate_byte();
            if (r < 0)
                return JPEG_BROKEN;
            u32 a = i >= S.bpp ? S.up[i - S.bpp] : 0, b = S.up[i], c = i >= S.bpp ? above_left[j] : 0;
            u32 v = (u32)r + (filter == 1 ? a : filter == 2 ? b : filter == 3 ? (a + b) >> 1 : filter == 4 ? paeth(a, b, c) : 0);
            above_left[j] = (u8)b;
            S.up[i] = (u8)v;
            if (S.depth < 8) {
                /* Pixels of 1, 2 or 4 bits, the first in the byte's top bits. */
                u32 mask = (1u << S.depth) - 1, scale = S.depth == 1 ? 255 : S.depth == 2 ? 85 : 17;
                for (u32 k = 8; k && x < S.width; x++) {
                    k -= S.depth;
                    if (in) {
                        u32 p = v >> k & mask, g = S.colour == 3 ? T.grey[p] : p * scale;
                        carry += g;
                        u32 add = carry >> (2 * S.shift);
                        carry -= add << (2 * S.shift);
                        sums_add(x >> S.shift, add);
                    }
                }
            } else if (++j == S.bpp) {
                j = 0;
                if (in) {
                    const u8 *s = S.up + i + 1 - S.bpp;
                    u32 g = S.colour == 3 ? T.grey[s[0]]
                            : S.colour >= 2 && S.colour != 4
                                ? (54 * s[0] + 183 * s[S.sample_bytes] + 19 * s[2 * S.sample_bytes] + 128) >> 8
                                : s[0];
                    if (S.colour == 4 || S.colour == 6)
                        g = on_white(g, s[S.bpp - S.sample_bytes]);
                    carry += g;
                    u32 v = carry >> (2 * S.shift);
                    carry -= v << (2 * S.shift);
                    sums_add(x >> S.shift, v);
                }
                x++;
            }
        }
        S.row++;
        if ((i32)(until - NOW_US()) <= 0)
            break;
    }
    return S.row < jpeg_height ? JPEG_MORE : JPEG_DONE;
}
