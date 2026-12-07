/* Podcast Descriptions: 3.1.1 reads every episode's description (database kind 14) whole into a heap pool at each
 * import and never shows it. This keeps only where each description is in iTunesDB and gives the heap back. Ticket
 * 0133 in the installer repository; the findings are docs/research/podcasts-on-3-1-1.md (ticket 0051), and the
 * design is in README.md.
 *
 * The importer switches on an mhod's kind at 0xb6c14. For kind 14 the hook records the track, the file offset of the
 * mhod's body and its length, and turns the kind into 0, which seeks past the body as for every kind 3.1.1 skips.
 * The track's description handle then stays as it is for a song with no description. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned char u8;

extern int apple_file_tell(u32 file, u32 *position);

#define KIND_DESCRIPTION 14
#define KIND_SKIPPED 0
#define SP_HEADER_LEN 0x410
#define SP_LEN 0x414
#define STREAM_SWAPPED 0x83
/* A string mhod's body: its encoding, the text's length in bytes, two more words, then the text. */
#define STRING_HEADER 16
#define TABLE_START 32

static const struct rainbos_api *rb;

/* Each description the import found: the track record, the file offset of the mhod's body, and its length. */
struct place {
    u32 track, offset, length;
};
static struct place *table;
static u32 table_len, table_cap;

static u32 word(u32 address) { return *(volatile u32 *)address; }

/* An import reads the tracks again, and the records the table names go with the old database. */
void on_import_tracks(u32 *r)
{
    (void)r;
    rb->free(table);
    table = 0;
    table_len = table_cap = 0;
}

static int grow(void)
{
    u32 cap = table_cap ? 2 * table_cap : TABLE_START;
    struct place *t;
    if (table_len < table_cap)
        return 1;
    t = rb->alloc(cap * sizeof *t);
    if (!t)
        return 0;
    for (u32 i = 0; i < table_len; i++)
        t[i] = table[i];
    rb->free(table);
    table = t;
    table_cap = cap;
    return 1;
}

/* An mhod's kind in r0. A description is recorded and skipped; if the table has no room, or the database is
 * big-endian, it is read as stock reads it. */
void on_import_kind(u32 *r)
{
    u32 sp = RAINBOS_SP(r), length = word(sp + SP_LEN) - word(sp + SP_HEADER_LEN), at[2];
    if (r[0] != KIND_DESCRIPTION || *(volatile u8 *)(r[7] + STREAM_SWAPPED))
        return;
    if (length > STRING_HEADER) {
        if (apple_file_tell(word(r[7]), at) || at[1] || !grow())
            return;
        table[table_len].track = r[4];
        table[table_len].offset = at[0];
        table[table_len].length = length;
        table_len++;
    }
    r[0] = KIND_SKIPPED;
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
}
