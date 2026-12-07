/* Flash Cache: on flash, the music read-ahead cache asks for 32 blocks of 256 KiB, 8 MiB, instead of Apple's 128
 * (installer tickets 0037 and 0131).
 *
 * 0x31c9c sizes the cache just after the import, with `mov r2, #0x80` at 0x31cc8 as the block count it asks
 * 0x49d40 for; it has one caller, in the database parse driver. The core loads extensions when that driver starts,
 * so rainbos_init runs before it and rewrites the immediate. A hard disk keeps Apple's request: the cache lets the
 * drive spin down between reads. Read-ahead takes min(file remaining, cache capacity) at 0x319a0, so nothing else
 * assumes a block count.
 *
 * The disk is told by the core's rule, which names it in heap.txt: the model and firmware revision Apple keeps from
 * the IDENTIFY reply in the ATA device object at *0x1041fb90, at +0x13 and +0x3b. A disk is a hard disk when the
 * model names one of Apple's drive makers or has a word starting with one of their model prefixes and a digit,
 * unless either string says iFlash; any other disk is flash, as RepriseOS decides on the Classic. */

#include "rainbos.h"

#define CACHE_REQUEST 0x31cc8
#define CACHE_REQUEST_APPLE 0xe3a02080u /* mov r2, #0x80 */
#define CACHE_REQUEST_FLASH 0xe3a02020u /* mov r2, #0x20 */

#define ATA_DEVICE 0x1041fb90u
#define ATA_MODEL 0x13
#define ATA_MODEL_BYTES 40
#define ATA_FIRMWARE 0x3b
#define ATA_FIRMWARE_BYTES 8
#define RAM_START 0x10000000u
#define RAM_END 0x12000000u

enum disk { DISK_UNKNOWN, DISK_HARD, DISK_FLASH };

static void ata_text(rainbos_u32 device, rainbos_u32 offset, rainbos_u32 n, char *out)
{
    rainbos_u32 i = 0;
    if (!(device & 3) && device >= RAM_START && device < RAM_END)
        for (; i < n; i++) {
            char c = *(volatile char *)(device + offset + i);
            if (!c)
                break;
            out[i] = c;
        }
    out[i] = 0;
}

/* The length of prefix when text starts with it, otherwise 0. */
static rainbos_u32 starts_with(const char *text, const char *prefix)
{
    rainbos_u32 i = 0;
    while (prefix[i] && text[i] == prefix[i])
        i++;
    return prefix[i] ? 0 : i;
}

static int contains(const char *text, const char *needle)
{
    for (; *text; text++)
        if (starts_with(text, needle))
            return 1;
    return 0;
}

/* Toshiba made the 4G's drives, and the Classic's came from Toshiba and Samsung; Hitachi's 1.8-inch drives are here
 * in case a 4G shipped with one. */
static int hard_disk_model(const char *model)
{
    static const char *const makers[] = {"TOSHIBA", "SAMSUNG", "HITACHI"};
    static const char *const prefixes[] = {"MK", "HS", "HTC", "HTS", "HMS"};
    for (rainbos_u32 i = 0; i < sizeof makers / sizeof *makers; i++)
        if (contains(model, makers[i]))
            return 1;
    for (const char *p = model; *p; p++) {
        if (p != model && p[-1] != ' ')
            continue;
        for (rainbos_u32 i = 0; i < sizeof prefixes / sizeof *prefixes; i++) {
            rainbos_u32 n = starts_with(p, prefixes[i]);
            if (n && p[n] >= '0' && p[n] <= '9')
                return 1;
        }
    }
    return 0;
}

static enum disk disk(void)
{
    char model[ATA_MODEL_BYTES + 1], firmware[ATA_FIRMWARE_BYTES + 1];
    rainbos_u32 device = *(volatile rainbos_u32 *)ATA_DEVICE;
    ata_text(device, ATA_MODEL, ATA_MODEL_BYTES, model);
    ata_text(device, ATA_FIRMWARE, ATA_FIRMWARE_BYTES, firmware);
    if (!model[0])
        return DISK_UNKNOWN;
    if (contains(model, "iFlash") || contains(firmware, "iFlash"))
        return DISK_FLASH;
    return hard_disk_model(model) ? DISK_HARD : DISK_FLASH;
}

void rainbos_init(const struct rainbos_api *api)
{
    enum disk kind = disk();
    if (kind != DISK_FLASH) {
        api->log(kind == DISK_HARD ? "flash-cache: a hard disk keeps Apple's 128 blocks"
                                   : "flash-cache: the disk is unknown; Apple's 128 blocks stay");
        return;
    }
    if (api->patch_word(CACHE_REQUEST, CACHE_REQUEST_APPLE, CACHE_REQUEST_FLASH) == 0)
        api->log("flash-cache: flash asks for 32 read-ahead blocks");
    else
        api->log("flash-cache: the cache request is not Apple's; left alone");
}
