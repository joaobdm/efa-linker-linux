.syntax unified
.cpu arm7tdmi
.arm

.section .startup, "ax", %progbits
.global _start
_start:
    b boot
    .space 188             @ Standard GBA header, supplied when installing.
boot:
    msr cpsr_c, #0xdf      @ System mode with interrupts disabled.
    ldr sp, =0x03007f00
    ldr r0, =__menu_rom
    ldr r1, =__menu_start
    ldr r2, =__menu_end
1:
    ldr r3, [r0], #4
    str r3, [r1], #4
    cmp r1, r2
    blo 1b
    ldr r0, =menu_main
    bx r0
    .ltorg

.section .menu.text, "ax", %progbits
.global run_game
.type run_game, %function
run_game:
    mov r0, #0xfc
    swi 0x010000           @ RegisterRamReset, retaining both RAM regions.
    ldr r0, =0x03007ffa
    mov r1, #0
    strb r1, [r0]         @ SoftReset starts the newly mapped cartridge.
    swi 0
1:
    b 1b
    .ltorg
