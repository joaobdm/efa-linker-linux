/* Game selection menu for the EFA-Linker Simple 512, ARM7TDMI. */
#include <stdint.h>

#define MMIO16(address) (*(volatile uint16_t *)(address))
#define VRAM ((volatile uint16_t *)0x06000000)
#define ROM_START 0x08000000u
#define BANK_BYTES 0x02000000u
#define BLOCK_BYTES 0x8000u
#define FLASH_BYTES (2 * BANK_BYTES)
#define MAX_GAMES 64
#define VISIBLE_ROWS 10
#define NAME_BASE (ROM_START + 0x7800u)

#define KEY_A 1
#define KEY_START 8
#define KEY_UP 64
#define KEY_DOWN 128

#define BACKGROUND 0x1883
#define FOREGROUND 0x7bde
#define SELECTED 0x2d26
#define ACCENT 0x4f66

struct game {
    uint16_t offset_blocks;
    uint16_t save_units;
    uint8_t save_size_units;
    char name[33];
};
static struct game games[MAX_GAMES];

void run_game(void) __attribute__((noreturn));

static void mapper_write(uint32_t reg, uint16_t value)
{
    MMIO16(0x09fe0000) = 0xd200;
    MMIO16(0x08000000) = 0x1500;
    MMIO16(0x08020000) = 0xd200;
    MMIO16(0x08040000) = 0x1500;
    MMIO16(reg) = value;
    MMIO16(0x09fc0000) = 0x1500;
}

static unsigned collect_games(void)
{
    const volatile uint16_t *boot = (const volatile uint16_t *)ROM_START;
    uint32_t offset = (uint32_t)boot[0xb8 / 2] * BLOCK_BYTES;
    uint8_t flag = boot[0xbe / 2] & 0xff;
    unsigned count = 0;
    uint16_t save_units = 0;
    unsigned bank = 0;

    while (flag == 0xce && offset >= BLOCK_BYTES && offset < FLASH_BYTES && count < MAX_GAMES) {
        if (offset >= BANK_BYTES && bank == 0) {
            bank = 1;
            mapper_write(0x09880000, bank);
        }
        // ROM wait-state 1 is the second address window of the mapper.
        const volatile uint8_t *header = (const volatile uint8_t *)(ROM_START + offset);
        const volatile uint16_t *words = (const volatile uint16_t *)header;
        uint32_t size = (uint32_t)words[0xb8 / 2] * BLOCK_BYTES;
        uint16_t save_size = header[0xba];
        flag = header[0xbe];
        if (header[0xb2] != 0x96 || !size || size > FLASH_BYTES - offset
                || (flag != 0xce && flag != 0xcf) || save_size > 128 - save_units)
            break;
        struct game *entry = &games[count++];
        entry->offset_blocks = offset / BLOCK_BYTES;
        entry->save_units = save_units;
        entry->save_size_units = save_size;
        for (unsigned i = 0; i < 12; ++i)
            entry->name[i] = (char)header[0xa0 + i];
        entry->name[12] = '\0';
        offset += size;
        save_units += save_size;
    }
    if (bank)
        mapper_write(0x09880000, 0);

    for (unsigned i = 0; i < count; ++i) {
        const volatile uint8_t *name = (const volatile uint8_t *)(NAME_BASE + i * 32);
        if (name[0] >= 32 && name[0] <= 126) {
            for (unsigned j = 0; j < 32; ++j)
                games[i].name[j] = (char)name[j];
            games[i].name[32] = '\0';
        }
    }
    return count;
}

/* Five-column glyphs. Each byte encodes one column from top to bottom. */
static const uint8_t glyphs[][5] = {
    {0x7e,0x09,0x09,0x09,0x7e}, {0x7f,0x49,0x49,0x49,0x36},
    {0x3e,0x41,0x41,0x41,0x22}, {0x7f,0x41,0x41,0x22,0x1c},
    {0x7f,0x49,0x49,0x49,0x41}, {0x7f,0x09,0x09,0x09,0x01},
    {0x3e,0x41,0x49,0x49,0x7a}, {0x7f,0x08,0x08,0x08,0x7f},
    {0x00,0x41,0x7f,0x41,0x00}, {0x20,0x40,0x41,0x3f,0x01},
    {0x7f,0x08,0x14,0x22,0x41}, {0x7f,0x40,0x40,0x40,0x40},
    {0x7f,0x02,0x0c,0x02,0x7f}, {0x7f,0x04,0x08,0x10,0x7f},
    {0x3e,0x41,0x41,0x41,0x3e}, {0x7f,0x09,0x09,0x09,0x06},
    {0x3e,0x41,0x51,0x21,0x5e}, {0x7f,0x09,0x19,0x29,0x46},
    {0x26,0x49,0x49,0x49,0x32}, {0x01,0x01,0x7f,0x01,0x01},
    {0x3f,0x40,0x40,0x40,0x3f}, {0x1f,0x20,0x40,0x20,0x1f},
    {0x3f,0x40,0x38,0x40,0x3f}, {0x63,0x14,0x08,0x14,0x63},
    {0x07,0x08,0x70,0x08,0x07}, {0x61,0x51,0x49,0x45,0x43},
    {0x3e,0x51,0x49,0x45,0x3e}, {0x00,0x42,0x7f,0x40,0x00},
    {0x62,0x51,0x49,0x49,0x46}, {0x22,0x41,0x49,0x49,0x36},
    {0x18,0x14,0x12,0x7f,0x10}, {0x2f,0x49,0x49,0x49,0x31},
    {0x3e,0x49,0x49,0x49,0x32}, {0x01,0x61,0x19,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36}, {0x26,0x49,0x49,0x49,0x3e},
    {0x08,0x08,0x08,0x08,0x08}, {0x00,0x60,0x60,0x00,0x00},
    {0x41,0x22,0x14,0x08,0x00}, {0x02,0x01,0x51,0x09,0x06},
};

static void text(unsigned x, unsigned y, const char *label, uint16_t color)
{
    for (; *label && x <= 234; ++label, x += 6) {
        unsigned ch = (uint8_t)*label;
        if (ch == ' ')
            continue;
        if (ch >= 'a' && ch <= 'z')
            ch -= 'a' - 'A';
        unsigned glyph = 39;
        if (ch >= 'A' && ch <= 'Z')
            glyph = ch - 'A';
        else if (ch >= '0' && ch <= '9')
            glyph = ch - '0' + 26;
        else if (ch == '-')
            glyph = 36;
        else if (ch == '.')
            glyph = 37;
        else if (ch == '>')
            glyph = 38;
        for (unsigned column = 0; column < 5; ++column)
            for (unsigned row = 0; row < 7; ++row)
                if ((glyphs[glyph][column] >> row) & 1)
                    VRAM[(y + row) * 240 + x + column] = color;
    }
}

static void fill(unsigned top, unsigned bottom, uint16_t color)
{
    for (unsigned index = top * 240; index < bottom * 240; ++index)
        VRAM[index] = color;
}

static void paint(unsigned count, unsigned selected, unsigned first)
{
    fill(0, 160, BACKGROUND);
    text(12, 10, "EFA LINKER MANAGER", ACCENT);
    if (count == 0) {
        text(12, 40, "NO GAMES ON THE CARTRIDGE", FOREGROUND);
        text(12, 56, "CONNECT USB TO ADD A GAME", FOREGROUND);
        return;
    }
    for (unsigned row = 0; row < VISIBLE_ROWS && first + row < count; ++row) {
        unsigned index = first + row;
        unsigned y = 27 + row * 11;
        if (index == selected) {
            fill(y - 2, y + 9, SELECTED);
            text(7, y, ">", ACCENT);
        }
        text(18, y, games[index].name, FOREGROUND);
    }
    text(12, 146, "UP DOWN - SELECT     A - PLAY", ACCENT);
}

static void launch(const struct game *entry)
{
    MMIO16(0x04000208) = 0; // IME
    MMIO16(0x04000200) = 0; // IE
    MMIO16(0x04000202) = 0x3fff; // IF, write one to clear
    if (entry->save_size_units > 23)
        mapper_write(0x09e00000, 0x28);
    mapper_write(0x09c00000, 0x400 | entry->save_units);
    mapper_write(0x09880000, entry->offset_blocks);
    run_game();
}

void menu_main(void)
{
    MMIO16(0x04000208) = 0;
    MMIO16(0x04000000) = 0x0403; // Mode 3 framebuffer, BG2 enabled
    unsigned count = collect_games();
    mapper_write(0x09e00000, 9);
    mapper_write(0x09e00000, 8);
    unsigned selected = 0;
    unsigned first = 0;
    uint16_t previous = 0;
    paint(count, selected, first);

    for (;;) {
        while (MMIO16(0x04000006) >= 160) {}
        while (MMIO16(0x04000006) < 160) {}
        uint16_t keys = ~MMIO16(0x04000130) & 0x03ff;
        uint16_t pressed = keys & ~previous;
        previous = keys;
        if (!count)
            continue;
        if (pressed & (KEY_A | KEY_START))
            launch(&games[selected]);
        if ((pressed & KEY_UP) && selected) {
            --selected;
            if (selected < first)
                first = selected;
        } else if ((pressed & KEY_DOWN) && selected + 1 < count) {
            ++selected;
            if (selected >= first + VISIBLE_ROWS)
                ++first;
        } else {
            continue;
        }
        paint(count, selected, first);
    }
}
