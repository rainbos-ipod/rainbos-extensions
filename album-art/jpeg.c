/* A small baseline JPEG decoder for Update Album Art, written from ITU-T T.81: it decodes the luminance only, at
 * 1/1, 1/2, 1/4 or 1/8 scale, and averages a centred square of it into 48 x 48 cells as it goes, so it never holds
 * the image. At 1/s scale each 8 x 8 block becomes 8/s x 8/s pixels from the inverse DCT of its first 8/s x 8/s
 * coefficients; at 1/8 that is the DC alone. The chrominance is decoded only to step over it.
 *
 * It decodes one scan: an interleaved scan holding the luminance, or a scan of the luminance alone. Progressive,
 * lossless, hierarchical and arithmetic-coded files, 12-bit samples, and four-component files are refused, so the
 * caller can count them. Everything is static and resumable, so the caller can decode a few MCUs at a time. */

#include "album_art.h"

/* The largest square side decoded: 256 pixels a cell, which keeps a cell's sum of 8-bit pixels within 16 bits. */
#define MAX_SIDE (16 * SIDE)
#define SCAN_WITHOUT_LUMA 100

struct component {
    u32 id, h, v, tq, td, ta;
    i32 pred;
};

u32 jpeg_width, jpeg_height, jpeg_scale;
u16 jpeg_sums[SIDE * SIDE] __attribute__((aligned(4)));

union decoder_tables decoder_tables;
#define quant decoder_tables.jpeg.quant
#define dc_tables decoder_tables.jpeg.dc
#define ac_tables decoder_tables.jpeg.ac
static u32 defined;
#define DEFINED_QUANT(t) (1u << (t))
#define DEFINED_DC(t) (1u << (4 + (t)))
#define DEFINED_AC(t) (1u << (6 + (t)))

static struct component comps[3];
static u32 ncomps, hmax, vmax;
static u32 restart_interval;

/* The scan: its components in order, and where it has got to in units, each an MCU or one block of a lone
 * component. */
static u32 scan_n, scan_comp[3];
static u32 units_wide, units_high, unit_x, unit_y, restart_left;

/* The bit reader: the next byte's file offset, up to 32 bits waiting from the top, and a marker met in the data. */
static u32 pos, end_pos;
static u32 bits;
static i32 nbits;
static u32 marker;
static int broken;
/* The data ended with no marker: a file cut off (ticket 0155). */
static int ran_out;
/* Adobe's APP14 transform, 0xff without one, and whether a JFIF APP0 came; and whether the three components are R,
 * G and B rather than YCbCr, which mixes them as the PNG decoder does: Rec. 709 in 256ths. */
static u32 adobe_transform, jfif, rgb;
static const u8 rgb_weight[3] = {54, 183, 19};
static u16 mix[64];

/* The luminance at 1/scale: block side `n`, the centred square's offset and side in pixels, a reciprocal for
 * mapping a pixel to its cell, and how many pixels each cell gets along one axis. */
static u32 n, off_x, off_y, square, recip;
static u16 cell_count[SIDE];
static i32 coef[64];

/* The natural position of each zigzag index, row * 8 + column. */
static const u8 zigzag[64] = {
    0,  1,  8,  16, 9,  2,  3,  10, 17, 24, 32, 25, 18, 11, 4,  5,  12, 19, 26, 33, 40, 48,
    41, 34, 27, 20, 13, 6,  7,  14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23,
    30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
};

/* The inverse DCT at n points: 4096 * C(u) / 2 * cos((2x + 1) u pi / 2n), C(0) = 1 / sqrt 2, row x, column u. The
 * scale is the full transform's, so n points of the reduced one are close to the averages of 8 / n pixels. */
static const i16 idct2[4] = {1448, 1448, 1448, -1448};
static const i16 idct4[16] = {
    1448, 1892, 1448, 784, 1448, 784, -1448, -1892, 1448, -784, -1448, 1892, 1448, -1892, 1448, -784,
};
static const i16 idct8[64] = {
    1448, 2009,  1892,  1703,  1448, 1138,  784,   400,   1448, 1703,  784,  -400,  -1448, -2009, -1892, -1138,
    1448, 1138,  -784,  -2009, -1448, 400,  1892,  1703,  1448, 400,   -1892, -1138, 1448, 1703,  -784,  -2009,
    1448, -400,  -1892, 1138,  1448, -1703, -784,  2009,  1448, -1138, -784, 2009,  -1448, -400,  1892,  -1703,
    1448, -1703, 784,   400,   -1448, 2009, -1892, 1138,  1448, -2009, 1892, -1703, 1448,  -1138, 784,   -400,
};

static int get_byte(void)
{
    if (pos >= end_pos)
        return -1;
    if (pos - window_at < window_len)
        return window[pos++ - window_at];
    const u8 *p = window_get(pos, 1);
    if (!p)
        return -1;
    pos++;
    return *p;
}

COLD static int get16(void)
{
    int a = get_byte(), b = get_byte();
    return a < 0 || b < 0 ? -1 : a << 8 | b;
}

/* Up to 25 or more bits waiting. After a marker, or the end of the data, it feeds zeros. */
static void fill(void)
{
    while (nbits <= 24) {
        int b = 0;
        if (!marker) {
            b = get_byte();
            if (b == 0xff) {
                int c;
                do
                    c = get_byte();
                while (c == 0xff);
                if (c != 0) {
                    marker = c < 0 ? 0xd9 : (u32)c;
                    ran_out |= c < 0;
                    b = 0;
                }
            } else if (b < 0) {
                marker = 0xd9;
                ran_out = 1;
                b = 0;
            }
        }
        bits |= (u32)b << (24 - nbits);
        nbits += 8;
    }
}

static u32 decode(const struct huff *h)
{
    if (nbits < 16)
        fill();
    u32 l = h->len[bits >> (32 - FAST_BITS)];
    if (l) {
        u32 s = h->sym[bits >> (32 - FAST_BITS)];
        bits <<= l;
        nbits -= l;
        return s;
    }
    for (l = FAST_BITS + 1; l <= 16; l++) {
        i32 code = (i32)(bits >> (32 - l));
        if (code <= h->maxcode[l]) {
            bits <<= l;
            nbits -= l;
            return h->vals[code + h->valoff[l]];
        }
    }
    broken = 1;
    return 0;
}

static u32 receive(u32 s)
{
    if (nbits < (i32)s)
        fill();
    u32 v = bits >> (32 - s);
    bits <<= s;
    nbits -= s;
    return v;
}

static i32 extend(u32 v, u32 s)
{
    return v < (1u << (s - 1)) ? (i32)v - (i32)(1u << s) + 1 : (i32)v;
}

/* Builds a table; -1 for one with more codes of a length than fit in it. */
COLD static int build(struct huff *h, const u8 *counts, const u8 *vals, u32 total)
{
    u32 code = 0, k = 0;
    for (u32 i = 0; i < (1 << FAST_BITS); i++)
        h->len[i] = 0;
    for (u32 i = 0; i < total; i++)
        h->vals[i] = vals[i];
    for (u32 l = 1; l <= 16; l++) {
        if (code + counts[l - 1] > (1u << l))
            return -1;
        h->valoff[l] = (i32)k - (i32)code;
        for (u32 i = 0; i < counts[l - 1]; i++, k++, code++)
            if (l <= FAST_BITS)
                for (u32 j = 0; j < (1u << (FAST_BITS - l)); j++) {
                    h->len[(code << (FAST_BITS - l)) + j] = (u8)l;
                    h->sym[(code << (FAST_BITS - l)) + j] = vals[k];
                }
        h->maxcode[l] = counts[l - 1] ? (i32)code - 1 : -1;
        code <<= 1;
    }
    return 0;
}

/* The next marker after the entropy-coded data, for a scan this does not decode, or a restart. */
COLD static u32 next_marker(void)
{
    if (marker) {
        u32 m = marker;
        marker = 0;
        return m;
    }
    for (;;) {
        int b = get_byte();
        if (b < 0) {
            ran_out = 1;
            return 0xd9;
        }
        if (b != 0xff)
            continue;
        do
            b = get_byte();
        while (b == 0xff);
        if (b < 0) {
            ran_out = 1;
            return 0xd9;
        }
        if (b != 0)
            return (u32)b;
    }
}

/* The first and last cell a pixel of the centred square adds to: one cell when the square is at least 48 pixels,
 * else every cell whose sample point it holds. Returns 0 outside the square. */
static int cells(i32 p, u32 *lo, u32 *hi)
{
    if (p < 0 || (u32)p >= square)
        return 0;
    if (square == 1) {
        /* Its reciprocal, 2^32, does not fit in 32 bits. */
        *lo = 0;
        *hi = SIDE - 1;
    } else if (square >= SIDE) {
        *lo = *hi = (u32)(((u64)((u32)p * SIDE) * recip) >> 32);
    } else {
        *lo = (u32)(((u64)((u32)p * SIDE + square - 1) * recip) >> 32);
        *hi = (u32)(((u64)((u32)(p + 1) * SIDE + square - 1) * recip) >> 32) - 1;
    }
    return 1;
}

int sums_start(u32 shift)
{
    u32 side = jpeg_width < jpeg_height ? jpeg_width : jpeg_height;
    jpeg_scale = 1u << shift;
    square = side >> shift;
    if (square > MAX_SIDE || !square)
        return -1;
    off_x = ((jpeg_width - side) / 2) >> shift;
    off_y = ((jpeg_height - side) / 2) >> shift;
    recip = square == 1 ? 0 : udiv(0xffffffffu, square) + 1;
    for (u32 i = 0; i < SIDE; i++)
        cell_count[i] = 0;
    for (u32 p = 0; p < square; p++) {
        u32 lo, hi;
        cells((i32)p, &lo, &hi);
        for (u32 c = lo; c <= hi; c++)
            cell_count[c]++;
    }
    for (u32 i = 0; i < SIDE * SIDE; i++)
        jpeg_sums[i] = 0;
    return 0;
}

static u32 row_lo, row_hi;

int sums_row(u32 y)
{
    return cells((i32)y - (i32)off_y, &row_lo, &row_hi);
}

void sums_add(u32 x, u32 v)
{
    u32 lo, hi;
    if (!cells((i32)x - (i32)off_x, &lo, &hi))
        return;
    for (u32 cy = row_lo; cy <= row_hi; cy++)
        for (u32 cx = lo; cx <= hi; cx++)
            jpeg_sums[cy * SIDE + cx] += (u16)v;
}

static u8 clamp(i32 v)
{
    return v < 0 ? 0 : v > 255 ? 255 : (u8)v;
}

/* A coefficient held within what 8-bit samples can give, +-1,024 and some, so a broken file's cannot overflow the
 * inverse DCT. */
static i32 coefficient(i32 v)
{
    return v < -4096 ? -4096 : v > 4096 ? 4096 : v;
}

/* One block of component `which` at x, y in pixels at the scale: the inverse DCT, added to its cells; for RGB,
 * mixed with the MCU's other two first. */
static void add_block(u32 x0, u32 y0, u32 which)
{
    u8 px[64];
    if (n == 1) {
        px[0] = clamp(((coef[0] + 4) >> 3) + 128);
    } else {
        const i16 *t = n == 2 ? idct2 : n == 4 ? idct4 : idct8;
        i32 tmp[64];
        for (u32 v = 0; v < n; v++)
            for (u32 x = 0; x < n; x++) {
                i32 s = 0;
                for (u32 u = 0; u < n; u++)
                    s += coef[v * n + u] * t[x * n + u];
                tmp[v * n + x] = s >> 8;
            }
        for (u32 y = 0; y < n; y++)
            for (u32 x = 0; x < n; x++) {
                long long s = 0;
                for (u32 v = 0; v < n; v++)
                    s += (long long)t[y * n + v] * tmp[v * n + x];
                px[y * n + x] = clamp(((s + (1 << 15)) >> 16) + 128);
            }
    }
    if (rgb) {
        for (u32 i = 0; i < n * n; i++)
            mix[i] = (u16)((which ? mix[i] : 0) + px[i] * rgb_weight[which]);
        if (which != 2)
            return;
        for (u32 i = 0; i < n * n; i++)
            px[i] = (u8)((mix[i] + 128) >> 8);
    }
    u32 xlo[8], xhi[8];
    int xin[8];
    for (u32 x = 0; x < n; x++)
        xin[x] = cells((i32)(x0 + x) - (i32)off_x, &xlo[x], &xhi[x]);
    for (u32 y = 0; y < n; y++) {
        u32 ylo, yhi;
        if (!cells((i32)(y0 + y) - (i32)off_y, &ylo, &yhi))
            continue;
        for (u32 cy = ylo; cy <= yhi; cy++)
            for (u32 x = 0; x < n; x++)
                if (xin[x])
                    for (u32 cx = xlo[x]; cx <= xhi[x]; cx++)
                        jpeg_sums[cy * SIDE + cx] += px[y * n + x];
    }
}

/* One block of component c: the luminance's first n x n coefficients are kept and added at x, y in pixels at the
 * scale, the rest only read past. */
static void block(struct component *c, u32 which, u32 x, u32 y)
{
    int luma = which == 0 || rgb;
    const struct huff *dc = &dc_tables[c->td], *ac = &ac_tables[c->ta];
    const u16 *q = quant[c->tq];
    u32 t = decode(dc);
    if (t > 15) {
        broken = 1;
        return;
    }
    c->pred = coefficient(c->pred + (t ? extend(receive(t), t) : 0));
    if (luma) {
        for (u32 i = 0; i < n * n; i++)
            coef[i] = 0;
        coef[0] = coefficient(c->pred * q[0]);
    }
    for (u32 k = 1; k < 64;) {
        u32 rs = decode(ac), r = rs >> 4, s = rs & 15;
        if (!s) {
            if (r != 15)
                break;
            k += 16;
            continue;
        }
        k += r;
        if (k > 63) {
            broken = 1;
            return;
        }
        u32 v = receive(s);
        if (luma) {
            u32 row = zigzag[k] >> 3, col = zigzag[k] & 7;
            if (row < n && col < n)
                coef[row * n + col] = coefficient(extend(v, s) * q[k]);
        }
        k++;
    }
    if (luma)
        add_block(x, y, which);
}

/* The scan's next unit: an MCU, or one luminance block in a scan of it alone. */
static void unit(void)
{
    if (scan_n == 1) {
        block(&comps[0], 0, unit_x * n, unit_y * n);
        return;
    }
    for (u32 i = 0; i < scan_n; i++) {
        struct component *c = &comps[scan_comp[i]];
        for (u32 by = 0; by < c->v; by++)
            for (u32 bx = 0; bx < c->h; bx++)
                block(c, scan_comp[i], (unit_x * c->h + bx) * n, (unit_y * c->v + by) * n);
    }
}

COLD static void restart(void)
{
    u32 m = next_marker();
    if (m < 0xd0 || m > 0xd7)
        broken = 1;
    bits = 0;
    nbits = 0;
    for (u32 i = 0; i < ncomps; i++)
        comps[i].pred = 0;
    restart_left = restart_interval;
}

COLD static int start_scan(void)
{
    int len = get16(), ns = get_byte();
    if (len < 0 || ns < 1 || ns > 3 || len != 6 + 2 * ns)
        return JPEG_BROKEN;
    int has_luma = 0;
    for (int i = 0; i < ns; i++) {
        int id = get_byte(), tables = get_byte();
        u32 c = 0;
        while (c < ncomps && comps[c].id != (u32)id)
            c++;
        if (c == ncomps || tables < 0)
            return JPEG_BROKEN;
        comps[c].td = (u32)tables >> 4;
        comps[c].ta = (u32)tables & 15;
        if (comps[c].td > 1 || comps[c].ta > 1)
            return JPEG_UNSUPPORTED;
        if (!(defined & DEFINED_DC(comps[c].td)) || !(defined & DEFINED_AC(comps[c].ta)) ||
            !(defined & DEFINED_QUANT(comps[c].tq)))
            return JPEG_BROKEN;
        scan_comp[i] = c;
        has_luma |= c == 0;
    }
    int ss = get_byte(), se = get_byte(), a = get_byte();
    if (ss != 0 || se != 63 || a != 0)
        return JPEG_BROKEN;
    if (!has_luma)
        return SCAN_WITHOUT_LUMA;
    /* RGB needs all three in one scan, each a block an MCU, in order. */
    rgb = ncomps == 3 && (adobe_transform == 0 ||
                          (adobe_transform == 0xff && !jfif && comps[0].id == 'R' && comps[1].id == 'G' &&
                           comps[2].id == 'B'));
    if (rgb && (ns != 3 || hmax != 1 || vmax != 1 || scan_comp[0] != 0 || scan_comp[1] != 1 || scan_comp[2] != 2))
        return JPEG_UNSUPPORTED;
    scan_n = (u32)ns;
    struct component *y = &comps[0];
    if (scan_n == 1) {
        units_wide = (udiv(jpeg_width * y->h + hmax - 1, hmax) + 7) >> 3;
        units_high = (udiv(jpeg_height * y->v + vmax - 1, vmax) + 7) >> 3;
    } else {
        if (y->h != hmax || y->v != vmax)
            return JPEG_UNSUPPORTED;
        units_wide = udiv(jpeg_width + 8 * hmax - 1, 8 * hmax);
        units_high = udiv(jpeg_height + 8 * vmax - 1, 8 * vmax);
    }
    for (u32 i = 0; i < ncomps; i++)
        comps[i].pred = 0;
    unit_x = unit_y = 0;
    restart_left = restart_interval;
    bits = 0;
    nbits = 0;
    marker = 0;
    return JPEG_MORE;
}

COLD static int start_frame(void)
{
    int len = get16(), precision = get_byte(), h = get16(), w = get16(), nf = get_byte();
    if (len < 0 || precision < 0 || h < 0 || w < 0 || nf < 0)
        return JPEG_BROKEN;
    if (nf == 4)
        return JPEG_CMYK;
    if (precision != 8 || h == 0 || (nf != 1 && nf != 3))
        return JPEG_UNSUPPORTED;
    if (w == 0 || len != 8 + 3 * nf)
        return JPEG_BROKEN;
    jpeg_width = (u32)w;
    jpeg_height = (u32)h;
    if (jpeg_width * jpeg_height > MAX_PIXELS)
        return PICTURE_TOO_LARGE;
    ncomps = (u32)nf;
    hmax = vmax = 1;
    for (u32 i = 0; i < ncomps; i++) {
        int id = get_byte(), hv = get_byte(), tq = get_byte();
        if (id < 0 || hv < 0 || tq < 0)
            return JPEG_BROKEN;
        comps[i].id = (u32)id;
        comps[i].h = (u32)hv >> 4;
        comps[i].v = (u32)hv & 15;
        comps[i].tq = (u32)tq;
        if (comps[i].h < 1 || comps[i].h > 4 || comps[i].v < 1 || comps[i].v > 4 || tq > 3)
            return JPEG_BROKEN;
        if (comps[i].h > hmax)
            hmax = comps[i].h;
        if (comps[i].v > vmax)
            vmax = comps[i].v;
    }
    /* The scale: the smallest decode whose square is still at least 48 pixels. */
    u32 side = jpeg_width < jpeg_height ? jpeg_width : jpeg_height, shift = 3;
    while (shift > 0 && (side >> shift) < SIDE)
        shift--;
    n = 8u >> shift;
    if (sums_start(shift))
        return JPEG_UNSUPPORTED;
    return JPEG_MORE;
}

COLD static int define_quant(void)
{
    int len = get16() - 2;
    while (len > 0) {
        int pt = get_byte();
        if (pt < 0 || (pt & 15) > 3 || (pt >> 4) > 1)
            return JPEG_BROKEN;
        u16 *q = quant[pt & 15];
        for (u32 k = 0; k < 64; k++) {
            int v = pt >> 4 ? get16() : get_byte();
            if (v < 0)
                return JPEG_BROKEN;
            q[k] = (u16)v;
        }
        defined |= DEFINED_QUANT(pt & 15);
        len -= 1 + (pt >> 4 ? 128 : 64);
    }
    return len == 0 ? JPEG_MORE : JPEG_BROKEN;
}

COLD static int define_huff(void)
{
    int len = get16() - 2;
    while (len > 0) {
        u8 counts[16], vals[256];
        int tc = get_byte(), total = 0;
        if (tc < 0 || (tc >> 4) > 1)
            return JPEG_BROKEN;
        if ((tc & 15) > 1)
            return JPEG_UNSUPPORTED;
        for (u32 i = 0; i < 16; i++) {
            int c = get_byte();
            if (c < 0)
                return JPEG_BROKEN;
            counts[i] = (u8)c;
            total += c;
        }
        if (total > 256)
            return JPEG_BROKEN;
        for (int i = 0; i < total; i++) {
            int v = get_byte();
            if (v < 0)
                return JPEG_BROKEN;
            vals[i] = (u8)v;
        }
        if (build(tc >> 4 ? &ac_tables[tc & 15] : &dc_tables[tc & 15], counts, vals, (u32)total))
            return JPEG_BROKEN;
        defined |= tc >> 4 ? DEFINED_AC(tc & 15) : DEFINED_DC(tc & 15);
        len -= 17 + total;
    }
    return len == 0 ? JPEG_MORE : JPEG_BROKEN;
}

int jpeg_start(u32 offset, u32 end)
{
    pos = offset;
    end_pos = end;
    defined = 0;
    restart_interval = 0;
    marker = 0;
    broken = 0;
    ran_out = 0;
    ncomps = 0;
    adobe_transform = 0xff;
    jfif = 0;
    if (get_byte() != 0xff || get_byte() != 0xd8)
        return JPEG_BROKEN;
    for (;;) {
        u32 m = next_marker();
        int r = JPEG_MORE;
        if (m == 0xc0 || m == 0xc1)
            r = ncomps ? JPEG_BROKEN : start_frame();
        else if (m == 0xc2 || m == 0xc6 || m == 0xca || m == 0xce)
            return JPEG_PROGRESSIVE;
        else if ((m >= 0xc3 && m <= 0xcf && m != 0xc4 && m != 0xc8 && m != 0xcc) || m == 0xde)
            return JPEG_UNSUPPORTED;
        else if (m == 0xc4)
            r = define_huff();
        else if (m == 0xdb)
            r = define_quant();
        else if (m == 0xdd) {
            int len = get16(), ri = get16();
            if (len != 4 || ri < 0)
                return JPEG_BROKEN;
            restart_interval = (u32)ri;
        } else if (m == 0xda) {
            if (!ncomps)
                return JPEG_BROKEN;
            r = start_scan();
            if (r == SCAN_WITHOUT_LUMA) {
                /* A scan without the luminance: read past its data to the next marker. */
                marker = 0;
                marker = next_marker();
                continue;
            }
            return r;
        } else if (m == 0xd9) {
            return JPEG_BROKEN;
        } else if (m >= 0xd0 && m <= 0xd7) {
            continue;
        } else {
            int len = get16();
            if (len < 2)
                return JPEG_BROKEN;
            u32 at = pos;
            if (m == 0xe0 && len >= 7) {
                const u8 *a = window_get(at, 5);
                jfif |= a && a[0] == 'J' && a[1] == 'F' && a[2] == 'I' && a[3] == 'F' && !a[4];
            } else if (m == 0xee && len >= 14) {
                const u8 *a = window_get(at, 12);
                if (a && a[0] == 'A' && a[1] == 'd' && a[2] == 'o' && a[3] == 'b' && a[4] == 'e')
                    adobe_transform = a[11];
            }
            pos = at + (u32)len - 2;
        }
        if (r != JPEG_MORE)
            return r;
    }
}

/* After the last MCU: the end marker next, or, after a scan of the luminance alone that more scans follow, as the
 * last two bytes of the data, but for a little padding after it. */
COLD static int ends_whole(void)
{
    u32 m = next_marker();
    if (ran_out)
        return 0;
    if (m == 0xd9)
        return 1;
    for (u32 back = 2; back <= 32 && back <= end_pos; back++) {
        const u8 *p = window_get(end_pos - back, 2);
        if (!p)
            return 0;
        if (p[0] == 0xff && p[1] == 0xd9)
            return 1;
        if (p[1])
            return 0;
    }
    return 0;
}

int jpeg_step(u32 until)
{
    while (unit_y < units_high) {
        if (restart_interval && !restart_left)
            restart();
        unit();
        /* Out of data before the last MCU: the file was cut off. */
        if (broken || ran_out)
            return JPEG_BROKEN;
        restart_left--;
        if (++unit_x == units_wide) {
            unit_x = 0;
            unit_y++;
        }
        if ((i32)(until - NOW_US()) <= 0)
            break;
    }
    if (unit_y < units_high)
        return JPEG_MORE;
    return ends_whole() ? JPEG_DONE : JPEG_BROKEN;
}

void jpeg_picture(u8 *out)
{
    /* The cells' averages, in sixteenths of a grey level, in place of their sums. */
    i16 *lum = (i16 *)jpeg_sums;
    for (u32 cy = 0; cy < SIDE; cy++)
        for (u32 cx = 0; cx < SIDE; cx++) {
            u32 count = (u32)cell_count[cy] * cell_count[cx];
            u32 sum = jpeg_sums[cy * SIDE + cx];
            lum[cy * SIDE + cx] = (i16)(count ? udiv(sum * 16 + count / 2, count) : 0);
        }
    /* Floyd-Steinberg to the four shades, as the installer's converter dithers: white 0 to black 3. */
    for (u32 i = 0; i < PICTURE_BYTES; i++)
        out[i] = 0;
    for (u32 y = 0; y < SIDE; y++)
        for (u32 x = 0; x < SIDE; x++) {
            i32 v = lum[y * SIDE + x];
            v = v < 0 ? 0 : v > 255 * 16 ? 255 * 16 : v;
            u32 q = v < 680 ? 0 : v < 2040 ? 1 : v < 3400 ? 2 : 3;
            out[y * ROWBYTES + x / 4] |= (u8)((3 - q) << (6 - 2 * (x % 4)));
            i32 e = v - (i32)q * 1360;
            if (x + 1 < SIDE)
                lum[y * SIDE + x + 1] += (i16)((e * 7) >> 4);
            if (y + 1 < SIDE) {
                if (x > 0)
                    lum[(y + 1) * SIDE + x - 1] += (i16)((e * 3) >> 4);
                lum[(y + 1) * SIDE + x] += (i16)((e * 5) >> 4);
                if (x + 1 < SIDE)
                    lum[(y + 1) * SIDE + x + 1] += (i16)(e >> 4);
            }
        }
}
