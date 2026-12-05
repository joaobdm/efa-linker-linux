ENTRY(_start)
SECTIONS {
    .startup 0x08000000 : { KEEP(*(.startup)) }
    .menu 0x03000000 : AT(LOADADDR(.startup) + SIZEOF(.startup)) {
        __menu_start = .;
        *(.menu.text) *(.text*) *(.rodata*)
        . = ALIGN(4);
        __menu_end = .;
    }
    __menu_rom = LOADADDR(.menu);
    .bss (NOLOAD) : { *(.bss*) *(COMMON) }
    /DISCARD/ : { *(.ARM.exidx*) *(.comment) }
    ASSERT(SIZEOF(.startup) + SIZEOF(.menu) <= 0x7800, "Menu overlaps the game name table")
    ASSERT(ADDR(.bss) + SIZEOF(.bss) < 0x03007000, "Menu overlaps its stack")
}
