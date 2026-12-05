# Rebuild the two images shipped with EFA Linker Manager.
SDCC ?= sdcc
CLANG ?= clang
OBJCOPY ?= llvm-objcopy
BUILD := ../build/firmware

.PHONY: all
all: fx1.ihx menu.rom

$(BUILD):
	mkdir -p $@

fx1.ihx: fx1.c | $(BUILD)
	$(SDCC) -mmcs51 --std-c11 --opt-code-speed --code-size 0x4000 $(SDCCFLAGS) -o $(BUILD)/fx1.ihx $<
	cp $(BUILD)/fx1.ihx $@

menu.rom: menu_start.S menu.c menu.ld | $(BUILD)
	$(CLANG) --target=arm-none-eabi -mcpu=arm7tdmi -marm -Oz -ffreestanding \
		-fno-unwind-tables -fno-asynchronous-unwind-tables -nostdlib -fuse-ld=lld \
		-Wl,-T,menu.ld -o $(BUILD)/menu.elf menu_start.S menu.c
	$(OBJCOPY) -O binary $(BUILD)/menu.elf $(BUILD)/menu.rom
	install -m 0644 $(BUILD)/menu.rom $@
