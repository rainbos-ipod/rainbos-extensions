/* A native harness for Album Art's player code, built by test_native.py with the address and undefined-behaviour
 * sanitizers. album_art.c and update.c are included for their statics; jpeg.c and png.c are linked. Apple's file
 * calls work on files held in memory, so a test can make an open fail, a write fall short, or a file be missing.
 *
 *   harness decode <picture>...                 each picture through the decoder its first bytes name
 *   harness song <song> [<out>]                 the picture Update Album Art takes from a song, decoded
 *   harness run <volume> <out> [options]        Update Album Art over a folder laid out as the player's volume
 *   harness fuzz <runs> <seed> <file>...        mutations of each file through the song and picture readers
 *   harness window <file> <offset>:<n>...      asks the shared window for bytes, each printing ptr or null
 *
 * run's options: --fail-open <path>=<first>:<count>:<error> fails <count> opens of a volume path from its <first>th,
 * counting from 1 and the open at boot; --short-write <path>=<n> makes the n-th write to it fall short;
 * --unmount-at-write <path>=<n> has disk mode unmount the volume inside the n-th write to it; --stop-after <n>
 * stops after n slices as Menu would; --runs <n> runs it n times, 0 for a boot alone; --hfs has the files act as
 * 3.1.1's HFS+ driver's do (tickets 0201 and 0204): a folder that is not there will not list, no file opens for
 * writing in one, a seek to the end of a file whose size is a whole number of 4,096-byte blocks, the empty file
 * included, moves there and answers 1, and one past the end fails. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <dirent.h>
#include <sys/stat.h>

#include "album_art.h"

/* ---- time ------------------------------------------------------------------------------------------------------- */

static unsigned clock_us;
/* Every read of the counter moves it on, so each slice ends. */
unsigned native_now(void)
{
    return clock_us += 37;
}

/* ---- files ------------------------------------------------------------------------------------------------------ */

#define MAX_FILES 2048
#define MAX_HANDLES 64

struct file {
    char path[256];
    unsigned char *data;
    unsigned size, cap;
    int present, opens, fail_first, fail_count, fail_error, short_write, unmount_at;
};
static struct file files[MAX_FILES];
static int nfiles;
static struct {
    int file, used;
    unsigned pos;
} handles[MAX_HANDLES];
static int opens_now;
/* The volume's folders, each a path from its root: those loaded and those apple_mkdir made. */
static char folders[256][256];
static int nfolders, hfs;
#define HFS_BLOCK 4096
/* Disk mode has unmounted the volume: every open from then on is counted as a fault. */
static int unmounted, opened_after_unmount;
static void unmount(void);

static void normalise(char *out, const char *in)
{
    unsigned i = 0;
    for (; in[i] && i < 255; i++)
        out[i] = in[i] == '/' ? '\\' : in[i];
    out[i] = 0;
}

static struct file *find_file(const char *path)
{
    char p[256];
    normalise(p, path);
    for (int i = 0; i < nfiles; i++)
        if (!strcasecmp(files[i].path, p))
            return &files[i];
    return 0;
}

static struct file *add_file(const char *path)
{
    struct file *f = find_file(path);
    if (f)
        return f;
    if (nfiles == MAX_FILES) {
        fprintf(stderr, "harness: too many files\n");
        exit(2);
    }
    f = &files[nfiles++];
    memset(f, 0, sizeof *f);
    normalise(f->path, path);
    return f;
}

static int folder_index(const char *path)
{
    char p[256];
    normalise(p, path);
    for (int i = 0; i < nfolders; i++)
        if (!strcasecmp(folders[i], p))
            return i;
    return -1;
}

static int folder_exists(const char *path)
{
    return !*path || folder_index(path) >= 0;
}

static void add_folder(const char *path)
{
    if (folder_exists(path))
        return;
    if (nfolders == (int)(sizeof folders / sizeof folders[0])) {
        fprintf(stderr, "harness: too many folders\n");
        exit(2);
    }
    normalise(folders[nfolders++], path);
}

/* The folder a path is in, "" for the root. */
static void parent_of(char *out, const char *path)
{
    normalise(out, path);
    char *slash = strrchr(out, '\\');
    *(slash ? slash : out) = 0;
}

static void put_bytes(struct file *f, unsigned at, const void *b, unsigned n)
{
    if (at + n > f->cap) {
        f->cap = (at + n) * 2 + 64;
        f->data = realloc(f->data, f->cap);
    }
    if (at > f->size)
        memset(f->data + f->size, 0, at - f->size);
    memcpy(f->data + at, b, n);
    if (at + n > f->size)
        f->size = at + n;
}

int apple_current_volume(void) { return 0; }

int apple_open(int volume, const char *path, int mode)
{
    (void)volume;
    struct file *f = find_file(path);
    if (unmounted) {
        opened_after_unmount++;
        printf("harness: opened %s after the unmount\n", path);
    }
    if (f && ++f->opens >= f->fail_first && f->opens < f->fail_first + f->fail_count)
        return f->fail_error;
    if (mode == 1 && (!f || !f->present))
        return -12;
    char parent[256];
    parent_of(parent, path);
    if (mode == 2 && hfs && !folder_exists(parent))
        return -12;
    if (mode == 2) {
        f = add_file(path);
        f->size = 0;
        f->present = 1;
    }
    for (int h = 0; h < MAX_HANDLES; h++)
        if (!handles[h].used) {
            handles[h].used = 1;
            handles[h].file = (int)(f - files);
            handles[h].pos = 0;
            opens_now++;
            return h + 3;
        }
    return -12;
}

static int handle(int fd)
{
    int h = fd - 3;
    if (fd < 0)
        return -1;
    if (h < 0 || h >= MAX_HANDLES || !handles[h].used) {
        fprintf(stderr, "harness: a call on fd %d, which is not open\n", fd);
        exit(3);
    }
    return h;
}

int apple_read(int fd, void *buf, unsigned len)
{
    int h = handle(fd);
    if (h < 0)
        return -1;
    struct file *f = &files[handles[h].file];
    if (handles[h].pos >= f->size)
        return -1;
    unsigned n = f->size - handles[h].pos < len ? f->size - handles[h].pos : len;
    memcpy(buf, f->data + handles[h].pos, n);
    handles[h].pos += n;
    return (int)n;
}

int apple_write(int fd, const void *buf, unsigned len)
{
    int h = handle(fd);
    if (h < 0)
        return -1;
    struct file *f = &files[handles[h].file];
    if (f->short_write && !--f->short_write && len > 1)
        len /= 2;
    if (f->unmount_at && !--f->unmount_at) {
        unmount();
        return -1;
    }
    put_bytes(f, handles[h].pos, buf, len);
    handles[h].pos += len;
    return (int)len;
}

int apple_seek(int fd, int offset, int whence)
{
    int h = handle(fd);
    if (h < 0)
        return -1;
    struct file *f = &files[handles[h].file];
    long to = whence == 1 ? (long)f->size + offset : offset;
    if (hfs && to > (long)f->size)
        return -7;
    if (to < 0 || to > (long)f->size)
        return -1;
    handles[h].pos = (unsigned)to;
    if (hfs && to == (long)f->size && f->size % HFS_BLOCK == 0)
        return 1;
    return (int)to;
}

void apple_close(int fd)
{
    int h = handle(fd);
    if (h < 0)
        return;
    handles[h].used = 0;
    opens_now--;
}

/* A folder's listing: the handle is the folder's index in a table of paths, and where the listing has got to. */
static char dir_path[8][256];
static int dir_next[8], dir_used[8];

int apple_opendir(int volume, const char *path, int a, int b, int c)
{
    (void)volume, (void)a, (void)b, (void)c;
    if (hfs && !folder_exists(path))
        return -12;
    for (int d = 0; d < 8; d++)
        if (!dir_used[d]) {
            dir_used[d] = 1;
            dir_next[d] = 0;
            normalise(dir_path[d], path);
            return d;
        }
    return -1;
}

int apple_readdir(int dir, char *buf, unsigned chars)
{
    size_t n = strlen(dir_path[dir]);
    while (dir_next[dir] < nfiles + nfolders) {
        int i = dir_next[dir]++;
        const char *p = i < nfiles ? files[i].path : folders[i - nfiles];
        if ((i >= nfiles || files[i].present) && !strncasecmp(p, dir_path[dir], n) && p[n] == '\\' &&
            !strchr(p + n + 1, '\\')) {
            snprintf(buf, chars, "%s", p + n + 1);
            return 0;
        }
    }
    return -1;
}

int apple_closedir(int dir)
{
    dir_used[dir] = 0;
    return 0;
}

int apple_mkdir(int volume, const char *path, int notify)
{
    char parent[256];
    (void)volume, (void)notify;
    if (folder_exists(path))
        return -22;
    parent_of(parent, path);
    if (!folder_exists(parent))
        return -12;
    add_folder(path);
    printf("harness: made %s\n", path);
    return 0;
}

/* ---- Apple's heap: the read-ahead cache has always filled ------------------------------------------------------- */

void *apple_alloc(unsigned bytes, int kind)
{
    (void)kind;
    return malloc(bytes);
}

void apple_free(void *block)
{
    free(block);
}

unsigned native_heap_free(void)
{
    return 2 * 1024 * 1024;
}

/* ---- Apple's interface, which the run never reaches here ------------------------------------------------------- */

void apple_copybits(const void *a, const void *b, const int *c, const int *d, unsigned e, unsigned f, unsigned g,
                    const int *h)
{
    (void)a, (void)b, (void)c, (void)d, (void)e, (void)f, (void)g, (void)h;
}
int apple_find_global(unsigned a, unsigned b, unsigned *c) { (void)a, (void)b, (void)c; return 0; }
int apple_call(unsigned a, unsigned b, unsigned c, unsigned *d, unsigned *e) { (void)a, (void)b, (void)c, (void)d, (void)e; return 0; }
void apple_store_ref(unsigned *a, unsigned b) { (void)a, (void)b; }
void apple_title_save(unsigned a, unsigned b) { (void)a, (void)b; }
void apple_title(unsigned a, unsigned b, unsigned c, unsigned d) { (void)a, (void)b, (void)c, (void)d; }
void apple_on_enter(unsigned a, unsigned b) { (void)a, (void)b; }
void apple_on_key(unsigned a, unsigned b, unsigned c, unsigned d) { (void)a, (void)b, (void)c, (void)d; }
void apple_on_return(unsigned a, unsigned b) { (void)a, (void)b; }
void apple_clear_key(unsigned a, unsigned b, unsigned c) { (void)a, (void)b, (void)c; }
void apple_list_header(unsigned a, unsigned b) { (void)a, (void)b; }
void apple_list_view(unsigned a, unsigned b) { (void)a, (void)b; }
unsigned apple_resource(unsigned a, int b) { (void)a, (void)b; return 0; }

#include "album_art.c"
#undef TYPE_STR
#include "update.c"

/* ---- the core's interface --------------------------------------------------------------------------------------- */

static int quiet;
static void h_log(const char *line)
{
    if (!quiet)
        printf("log: %s\n", line);
}
static void *h_alloc(rainbos_u32 n) { return malloc(n); }
static void h_free(void *p) { free(p); }
static unsigned next_id = 0x100;
static unsigned h_register_function(rainbos_function f) { (void)f; return next_id++; }
static unsigned h_register_string(const char *s) { (void)s; return next_id++; }
static unsigned h_register_value(rainbos_value v) { (void)v; return next_id++; }
static int h_replace_resource(rainbos_u32 type, int id, const void *stock, const void *data)
{
    (void)type, (void)id, (void)stock, (void)data;
    return 0;
}
static int h_add_setting(unsigned after, rainbos_u32 action, unsigned label, unsigned value)
{
    (void)after, (void)action, (void)label, (void)value;
    return 0;
}
static void (*unmount_handlers[4])(void);
static int unmount_count;
static int h_on_unmount(void (*f)(void))
{
    unmount_handlers[unmount_count++] = f;
    return 0;
}
static struct rainbos_api api;

/* Disk mode's unmount, as the core runs it: each extension's handler, then the volume is gone. */
static void unmount(void)
{
    for (int i = 0; i < unmount_count; i++)
        unmount_handlers[i]();
    unmounted = 1;
}

static void init_api(void)
{
    api.log = h_log;
    api.alloc = h_alloc;
    api.free = h_free;
    api.register_function = h_register_function;
    api.register_string = h_register_string;
    api.register_value = h_register_value;
    api.replace_resource = h_replace_resource;
    api.add_setting = h_add_setting;
    api.on_unmount = h_on_unmount;
    rb = &api;
}

/* ---- helpers ---------------------------------------------------------------------------------------------------- */

static unsigned char *read_host(const char *path, unsigned *size)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "harness: cannot read %s\n", path);
        exit(2);
    }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *b = malloc(n ? (size_t)n : 1);
    if (fread(b, 1, (size_t)n, f) != (size_t)n)
        exit(2);
    fclose(f);
    *size = (unsigned)n;
    return b;
}

static void write_host(const char *path, const void *b, unsigned n)
{
    FILE *f = fopen(path, "wb");
    if (!f || fwrite(b, 1, n, f) != n) {
        fprintf(stderr, "harness: cannot write %s\n", path);
        exit(2);
    }
    fclose(f);
}

static const char *const names[] = {"MORE", "DONE", "BROKEN", "PROGRESSIVE", "UNSUPPORTED", "INTERLACED", "NO_MEMORY",
                                     "TOO_LARGE", "CMYK"};

/* Decodes a picture at [at, end) of the file the window reads; prints the outcome and writes the picture. */
static int decode_at(u32 at, u32 end, const char *out)
{
    const u8 *m = window_get(at, 8);
    int is_png = m && m[0] == 0x89 && m[1] == 'P';
    if (!is_png && (!m || m[0] != 0xff || m[1] != 0xd8)) {
        printf("SKIP neither\n");
        return -1;
    }
    int r = is_png ? png_start(at, end) : jpeg_start(at, end);
    while (r == JPEG_MORE)
        r = is_png ? png_step(NOW_US() + 1000000) : jpeg_step(NOW_US() + 1000000);
    png_stop();
    if (r != JPEG_DONE) {
        printf("SKIP %s %s\n", is_png ? "png" : "jpeg", names[r]);
        return r;
    }
    u8 picture_out[PICTURE_BYTES];
    jpeg_picture(picture_out);
    printf("ART %s %ux%u 1/%u\n", is_png ? "png" : "jpeg", jpeg_width, jpeg_height, jpeg_scale);
    if (out)
        write_host(out, picture_out, PICTURE_BYTES);
    return r;
}

static int open_host(const char *path)
{
    struct file *f = add_file(path);
    unsigned n;
    unsigned char *b = read_host(path, &n);
    f->size = 0;
    f->present = 1;
    put_bytes(f, 0, b, n);
    free(b);
    return apple_open(0, path, READ);
}

/* Asks the window for bytes at offsets in a file: each <offset>:<n> prints ptr or null. */
static int cmd_window(int argc, char **argv)
{
    int fd = open_host(argv[0]);
    window_use(fd);
    for (int i = 1; i < argc; i++) {
        char *colon;
        unsigned long offset = strtoul(argv[i], &colon, 0);
        if (*colon != ':') {
            fprintf(stderr, "harness: window: want <offset>:<n>, not %s\n", argv[i]);
            return 2;
        }
        unsigned long n = strtoul(colon + 1, 0, 0);
        const u8 *p = window_get((u32)offset, (u32)n);
        printf("window %lu %lu %s\n", offset, n, p ? "ptr" : "null");
    }
    apple_close(fd);
    window_use(-1);
    return 0;
}

static int cmd_decode(int argc, char **argv)
{
    for (int i = 0; i < argc; i++) {
        int fd = open_host(argv[i]);
        window_use(fd);
        decode_at(0, files[handles[fd - 3].file].size, 0);
        apple_close(fd);
    }
    return 0;
}

static int cmd_song(const char *path, const char *out)
{
    song_fd = open_host(path);
    window_use(song_fd);
    u32 at, end;
    int found = NONE;
    skip_reason = 0;
    /* Each picture in turn, as a run tries them, until one decodes. */
    for (u32 n = 0; n < 16; n++) {
        found = song_picture(n, &at, &end);
        if (found == NONE)
            break;
        if (found == FOUND && decode_at(at, end, out) == JPEG_DONE)
            break;
    }
    if (found != FOUND)
        printf("%s %s\n", found == NONE ? "NONE" : "REFUSED", skip_reason ? skip_reason : "");
    apple_close(song_fd);
    song_fd = -1;
    return 0;
}

/* ---- a whole run ------------------------------------------------------------------------------------------------ */

static void load_tree(const char *root, const char *rel)
{
    char dir[1024];
    snprintf(dir, sizeof dir, "%s/%s", root, rel);
    DIR *d = opendir(dir);
    if (!d)
        return;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.')
            continue;
        char sub[1024], host[2048];
        snprintf(sub, sizeof sub, "%s%s%s", rel, *rel ? "/" : "", e->d_name);
        snprintf(host, sizeof host, "%s/%s", root, sub);
        struct stat st;
        if (stat(host, &st))
            continue;
        if (S_ISDIR(st.st_mode)) {
            add_folder(sub);
            load_tree(root, sub);
        } else {
            unsigned n;
            unsigned char *b = read_host(host, &n);
            struct file *f = add_file(sub);
            f->size = 0;
            f->present = 1;
            if (n)
                put_bytes(f, 0, b, n);
            free(b);
        }
    }
    closedir(d);
}

static void save_tree(const char *out)
{
    mkdir(out, 0755);
    for (int i = 0; i < nfolders; i++) {
        char host[2048], *p;
        snprintf(host, sizeof host, "%s/%s", out, folders[i]);
        for (p = host + strlen(out) + 1; *p; p++)
            if (*p == '\\') {
                *p = 0;
                mkdir(host, 0755);
                *p = '/';
            }
        mkdir(host, 0755);
    }
    for (int i = 0; i < nfiles; i++) {
        char host[2048], *p;
        if (!files[i].present)
            continue;
        snprintf(host, sizeof host, "%s/%s", out, files[i].path);
        for (p = host + strlen(out) + 1; *p; p++)
            if (*p == '\\') {
                *p = 0;
                mkdir(host, 0755);
                *p = '/';
            }
        write_host(host, files[i].data ? files[i].data : (unsigned char *)"", files[i].size);
    }
}

static int cmd_run(int argc, char **argv)
{
    const char *volume = argv[0], *out = argv[1];
    int stop_after = -1, slices = 0, runs = 1;
    load_tree(volume, "");
    for (int i = 2; i < argc; i++) {
        char path[256];
        int first, count, err;
        if (!strcmp(argv[i], "--fail-open") && i + 1 < argc &&
            sscanf(argv[++i], "%255[^=]=%d:%d:%d", path, &first, &count, &err) == 4) {
            struct file *f = add_file(path);
            f->fail_first = first;
            f->fail_count = count;
            f->fail_error = err;
        } else if (!strcmp(argv[i], "--unmount-at-write") && i + 1 < argc &&
                   sscanf(argv[++i], "%255[^=]=%d", path, &count) == 2) {
            add_file(path)->unmount_at = count;
        } else if (!strcmp(argv[i], "--short-write") && i + 1 < argc &&
                   sscanf(argv[++i], "%255[^=]=%d", path, &count) == 2) {
            add_file(path)->short_write = count;
        } else if (!strcmp(argv[i], "--stop-after") && i + 1 < argc) {
            stop_after = atoi(argv[++i]);
        } else if (!strcmp(argv[i], "--runs") && i + 1 < argc) {
            runs = atoi(argv[++i]);
        } else if (!strcmp(argv[i], "--hfs")) {
            hfs = 1;
        } else {
            fprintf(stderr, "harness: run: unknown option %s\n", argv[i]);
            return 2;
        }
    }
    rainbos_init(&api);
    for (int r = 0; r < runs; r++) {
        /* Unplugged: the volume is back. */
        unmounted = 0;
        begin();
        while (state == LOOKING || state == MAKING) {
            on_event(0);
            if (++slices == stop_after) {
                closed();
            }
            if (slices > 1000000) {
                printf("harness: the run never ended\n");
                return 1;
            }
        }
        wrap();
        printf("screen:");
        for (u32 i = 0; i < LINES; i++)
            if (lines[i][0])
                printf(" [%s]", lines[i]);
        printf("\nsays: %s\n", text);
    }
    covers_close();
    printf("open files: %d\n", opens_now);
    printf("opened after the unmount: %d\n", opened_after_unmount);
    save_tree(out);
    return 0;
}

/* ---- fuzzing ---------------------------------------------------------------------------------------------------- */

static unsigned long long rng;
static unsigned next_random(void)
{
    rng = rng * 6364136223846793005ull + 1442695040888963407ull;
    return (unsigned)(rng >> 33);
}

static int cmd_fuzz(int argc, char **argv)
{
    int runs = atoi(argv[0]);
    rng = strtoull(argv[1], 0, 0);
    quiet = 1;
    for (int k = 2; k < argc; k++) {
        unsigned n;
        unsigned char *seed = read_host(argv[k], &n), *b = malloc(n + 64);
        for (int r = 0; r < runs; r++) {
            unsigned len = n;
            memcpy(b, seed, n);
            for (unsigned m = 1 + next_random() % 8; m; m--) {
                unsigned at = len ? next_random() % len : 0, what = next_random() % 4;
                if (what == 0 && len)
                    b[at] ^= (unsigned char)(1u << (next_random() % 8));
                else if (what == 1 && len)
                    b[at] = (unsigned char)next_random();
                else if (what == 2 && len > 4)
                    len = at + 1;
                else if (len)
                    b[at] = (unsigned char)(next_random() % 2 ? 0xff : 0);
            }
            struct file *f = add_file("fuzz");
            f->size = 0;
            f->present = 1;
            put_bytes(f, 0, b, len);
            int fd = apple_open(0, "fuzz", READ);
            window_use(fd);
            window_at = 0;
            u32 at, end;
            song_fd = fd;
            skip_reason = 0;
            if ((len >= 3 && b[0] == 'I' && b[1] == 'D' && b[2] == '3') || (len >= 8 && !memcmp(b + 4, "ftyp", 4))) {
                for (u32 p = 0; p < 4; p++) {
                    int found = song_picture(p, &at, &end);
                    if (found == NONE)
                        break;
                    if (found == FOUND)
                        decode_at(at, end, 0);
                }
            } else {
                decode_at(0, len, 0);
            }
            song_fd = -1;
            apple_close(fd);
        }
        free(seed);
        free(b);
    }
    printf("fuzzed\n");
    return 0;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, 0, _IOLBF, 0);
    init_api();
    if (argc >= 4 && !strcmp(argv[1], "window"))
        return cmd_window(argc - 2, argv + 2);
    if (argc >= 3 && !strcmp(argv[1], "decode"))
        return cmd_decode(argc - 2, argv + 2);
    if (argc >= 3 && !strcmp(argv[1], "song"))
        return cmd_song(argv[2], argc > 3 ? argv[3] : 0);
    if (argc >= 4 && !strcmp(argv[1], "run"))
        return cmd_run(argc - 2, argv + 2);
    if (argc >= 5 && !strcmp(argv[1], "fuzz"))
        return cmd_fuzz(argc - 2, argv + 2);
    fprintf(stderr, "usage: harness decode|song|run|fuzz|window ...\n");
    return 2;
}
