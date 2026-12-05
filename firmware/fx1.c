/* EFA-Linker Simple 512 USB firmware for the Cypress CY7C64713.
 * Register definitions follow the Cypress EZ-USB technical reference.
 * The firmware runs from volatile RAM and never programs the FX1 EEPROM.
 */
#include <stdbool.h>
#include <stdint.h>

#define REG(name, address) static __xdata __at(address) volatile uint8_t name
REG(CPUCS, 0xe600);
REG(IFCONFIG, 0xe601);
REG(EP1OUTCFG, 0xe610);
REG(EP1INCFG, 0xe611);
REG(EP2CFG, 0xe612);
REG(EP4CFG, 0xe613);
REG(EP6CFG, 0xe614);
REG(EP8CFG, 0xe615);
REG(USBIRQ, 0xe65d);
REG(USBCS, 0xe680);
REG(TOGCTL, 0xe683);
REG(EP0BCH, 0xe68a);
REG(EP0BCL, 0xe68b);
REG(EP1OUTBC, 0xe68d);
REG(EP1INBC, 0xe68f);
REG(EP0CS, 0xe6a0);
REG(EP1OUTCS, 0xe6a1);
REG(EP1INCS, 0xe6a2);
static __xdata __at(0xe6b8) volatile uint8_t setup[8];
static __xdata __at(0xe740) volatile uint8_t control_data[64];
static __xdata __at(0xe780) volatile uint8_t command[64];
static __xdata __at(0xe7c0) volatile uint8_t reply[64];

static __sfr __at(0x80) IOA;
static __sfr __at(0x90) IOB;
static __sfr __at(0xb0) IOD;
static __sfr __at(0xb2) OEA;
static __sfr __at(0xb3) OEB;
static __sfr __at(0xb5) OED;
static __sbit __at(0x80) ADDRESS_STROBE;

enum {
    ADDRESS_LOW = 0xf0, ADDRESS_MID = 0xf1, ADDRESS_HIGH = 0xf2, BANK_LATCH = 0xf3,
    FLASH_LOW = 0x90, FLASH_HIGH = 0x91, FLASH_NEXT = 0xb2, FLASH_IDLE = 0xb0,
    FLASH_WRITE = 0xa0, SRAM_DESELECT = 0x70, SRAM_READ = 0x50, SRAM_WRITE = 0x60,
    GREEN = 0x83, RED = 0x43, PACKET_SIZE = 64,
};

enum {
    READ_FLASH = 1, PROGRAM_FLASH = 2, READ_SRAM = 3, PROGRAM_SRAM = 4,
    SET_RED = 5, SET_GREEN = 6, FLASH_COMMAND = 0x19, FLASH_WORD = 0x1a,
    SET_BANK = 0x6e,
};

enum {
    USB_SUDAV = 0x01, USB_RESET = 0x10, DISCONNECT = 0x08, RENUMERATE = 0x02,
    EP0_HANDSHAKE = 0x80, EP_STALL = 0x01, EP1_BUSY = 0x02,
};

static const __code uint8_t device_descriptor[] = {
    18, 1, 0x00, 0x02, 0, 0, 0, 64, 0x48, 0x05, 0x07, 0x10,
    0x02, 0x01, 0, 0, 0, 1,
};
static const __code uint8_t config_descriptor[] = {
    9, 2, 32, 0, 1, 1, 0, 0x80, 50,
    9, 4, 0, 0, 2, 0xff, 0, 0, 0,
    7, 5, 0x01, 2, 64, 0, 0,
    7, 5, 0x81, 2, 64, 0, 0,
};

static uint8_t configuration;
static uint8_t operation;
static uint16_t remaining;
static uint32_t address;
static bool write_failed;
static bool write_complete;

static void sync_register(void)
{
    __asm
        nop
        nop
        nop
        nop
    __endasm;
}

static void latch(uint8_t select, uint8_t value)
{
    IOD = select;
    IOB = value;
    ADDRESS_STROBE = 0;
    ADDRESS_STROBE = 1;
}

static void bus_address(uint32_t word)
{
    OEB = 0xff;
    latch(ADDRESS_HIGH, word >> 16);
    latch(ADDRESS_MID, word >> 8);
    latch(ADDRESS_LOW, word);
}

static void select_bank(uint8_t bank)
{
    OEB = 0xff;
    latch(BANK_LATCH, bank);
}

static void flash_pulse(uint8_t low, uint8_t high)
{
    IOB = high;
    ADDRESS_STROBE = 0;
    ADDRESS_STROBE = 1;
    IOB = low;
    IOD = FLASH_WRITE;
    IOD = FLASH_IDLE;
}

static void flash_command(uint32_t word, uint8_t value, uint8_t lanes)
{
    bus_address(word);
    IOD = FLASH_IDLE;
    while (lanes--)
        flash_pulse(value, 0);
    IOD = ADDRESS_HIGH;
}

static void flash_read_start(void)
{
    IOD = FLASH_IDLE;
    OEB = 0;
}

static void flash_read_packet(void)
{
    for (uint8_t i = 0; i < PACKET_SIZE;) {
        IOD = FLASH_LOW;
        reply[i++] = IOB;
        IOD = FLASH_HIGH;
        reply[i++] = IOB;
        IOD = FLASH_NEXT;
    }
}

static void sram_read_packet(void)
{
    for (uint8_t i = 0; i < PACKET_SIZE; ++i) {
        bus_address(address++);
        IOD = SRAM_DESELECT;
        OEB = 0;
        IOD = SRAM_READ;
        reply[i] = IOB;
        IOD = SRAM_DESELECT;
    }
}

static void sram_write_packet(void)
{
    for (uint8_t i = 0; i < PACKET_SIZE; ++i) {
        bus_address(address++);
        IOD = SRAM_DESELECT;
        IOB = command[i];
        IOD = SRAM_WRITE;
        IOD = SRAM_DESELECT;
    }
}

static bool flash_program_packet(void)
{
    flash_command(address, 0xe8, 2);
    flash_command(address, 15, 2);
    bus_address(address);
    IOD = FLASH_IDLE;
    for (uint8_t i = 0; i < PACKET_SIZE; i += 2)
        flash_pulse(command[i], command[i + 1]);
    flash_command(address, 0xd0, 2);
    address += 16;

    bus_address(address);
    flash_read_start();
    for (uint16_t tries = 0; tries < 60000; ++tries) {
        uint8_t first;
        uint8_t second;
        IOD = FLASH_LOW;
        first = IOB;
        IOD = FLASH_HIGH;
        sync_register();
        IOD = FLASH_IDLE;
        IOD = FLASH_LOW;
        second = IOB;
        IOD = FLASH_HIGH;
        sync_register();
        IOD = FLASH_IDLE;
        if ((first & second & 0x80) != 0) {
            IOD = ADDRESS_HIGH;
            return ((first | second) & 0x3a) == 0;
        }
        if (USBIRQ & USB_RESET)
            break;
    }
    IOD = ADDRESS_HIGH;
    return false;
}

static void reset_endpoints(void)
{
    remaining = 0;
    operation = 0;
    write_complete = false;
    write_failed = false;
    IOD = ADDRESS_HIGH;

    EP1OUTCS = 0;
    EP1INCS = 0;
    EP1OUTBC = 0;
}

static void send_descriptor(const __code uint8_t *data, uint8_t size)
{
    if (setup[7] == 0 && setup[6] < size)
        size = setup[6];
    for (uint8_t i = 0; i < size; ++i)
        control_data[i] = data[i];
    EP0BCH = 0;
    EP0BCL = size;
}

static void send_value(uint8_t value, uint8_t size)
{
    control_data[0] = value;
    control_data[1] = 0;
    EP0BCH = 0;
    EP0BCL = size;
}

static void handle_setup(void)
{
    uint8_t type = setup[0];
    uint8_t request = setup[1];
    uint8_t value = setup[2];
    uint8_t index = setup[4];
    bool accepted = true;

    if (type == 0x80 && request == 6 && value == 0 && setup[3] == 1) {
        send_descriptor(device_descriptor, sizeof device_descriptor);
    } else if (type == 0x80 && request == 6 && value == 0 && setup[3] == 2) {
        send_descriptor(config_descriptor, sizeof config_descriptor);
    } else if (type == 0x80 && request == 8) {
        send_value(configuration, 1);
    } else if (type == 0 && request == 9 && value <= 1) {
        configuration = value;
        reset_endpoints();
    } else if (type == 0x81 && request == 10 && index == 0) {
        send_value(0, 1);
    } else if (type == 1 && request == 11 && index == 0 && value == 0) {
        reset_endpoints();
    } else if (type == 0 && request == 5) {
        /* The SIE handles the USB address. */
    } else if ((type == 0x80 || type == 0x81 || type == 0x82) && request == 0) {
        uint8_t status = 0;
        if (type == 0x82) {
            if (index == 0x81)
                status = EP1INCS & EP_STALL;
            else if (index == 1)
                status = EP1OUTCS & EP_STALL;
        }
        send_value(status, 2);
    } else if (type == 2 && (request == 1 || request == 3) && value == 0) {
        uint8_t halt = request == 3 ? EP_STALL : 0;
        if (index == 1)
            EP1OUTCS = halt;
        else if (index == 0x81)
            EP1INCS = halt;
        else
            accepted = false;
        if (accepted && !halt) {
            uint8_t toggle = (index & 0x0f) | ((index & 0x80) ? 0x10 : 0);
            TOGCTL = toggle;
            TOGCTL = toggle | 0x20;
        }
    } else {
        accepted = false;
    }
    EP0CS = EP0_HANDSHAKE | (accepted ? 0 : EP_STALL);
}

static uint32_t command_address(void)
{
    return (uint32_t)command[1] | ((uint32_t)command[2] << 8)
        | ((uint32_t)command[3] << 16);
}

static bool valid_write(uint16_t packets, uint8_t op)
{
    if (packets == 0 || packets > 256)
        return false;
    if (op == PROGRAM_FLASH)
        return (address & 15) == 0 && address + ((uint32_t)packets << 4) <= 0x1000000UL;
    return (address & 63) == 0 && address + ((uint32_t)packets << 6) <= 0x80000UL;
}

static void accept_command(uint8_t size)
{
    uint8_t op = command[0];
    if (size == 1 && (op == SET_GREEN || op == SET_RED)) {
        IOA = op == SET_GREEN ? GREEN : RED;
        return;
    }
    if (remaining || write_complete || EP1INCS & EP1_BUSY)
        return;

    if (op == SET_BANK && size == 6 && command[1] < 2) {
        select_bank(command[1]);
    } else if (op == FLASH_COMMAND && size == 6) {
        flash_command(command_address(), command[4], 1);
    } else if (op == FLASH_WORD && size == 4) {
        bus_address(command_address());
        flash_read_start();
        flash_read_packet();
        IOD = ADDRESS_HIGH;
        EP1INBC = PACKET_SIZE;
    } else if ((op == READ_FLASH && size == 4) || (op == READ_SRAM && size == 5)) {
        address = command_address();
        if (op == READ_FLASH) {
            if (address > 0xffe000UL)
                return;
            bus_address(address);
            flash_read_start();
        } else if (command[4] || address > 0x7c000UL) {
            return;
        }
        operation = op;
        remaining = 256;
    } else if ((op == PROGRAM_FLASH || op == PROGRAM_SRAM) && size == 7) {
        address = command_address();
        uint16_t count = command[5] | ((uint16_t)command[6] << 8);
        if (command[4] == (op == PROGRAM_FLASH ? 0x68 : 0) && valid_write(count, op)) {
            operation = op;
            remaining = count;
            write_failed = false;
        }
    }
}

static void receive_data(uint8_t size)
{
    if (size != PACKET_SIZE) {
        write_failed = true;
    } else if (!write_failed) {
        if (operation == PROGRAM_FLASH)
            write_failed = !flash_program_packet();
        else
            sram_write_packet();
    }
    if (!--remaining) {
        operation = 0;
        write_complete = true;
    }
}

static void send_data(void)
{
    if (write_complete) {
        reply[0] = write_failed ? 1 : 0;
        EP1INBC = 1;
        write_complete = false;
    } else if (remaining && (operation == READ_FLASH || operation == READ_SRAM)) {
        if (operation == READ_FLASH)
            flash_read_packet();
        else
            sram_read_packet();
        if (!--remaining) {
            operation = 0;
            IOD = ADDRESS_HIGH;
        }
        EP1INBC = PACKET_SIZE;
    }
}

void main(void)
{
    CPUCS = (CPUCS & 0xe7) | 0x10;
    USBCS = DISCONNECT | RENUMERATE;
    IFCONFIG = 0xc0;
    IOA = GREEN;
    IOD = ADDRESS_LOW;
    IOB = 0;
    OEA = 0xff;
    OED = 0xff;
    select_bank(0);
    EP1OUTCFG = 0xa0;
    EP1INCFG = 0xa0;
    EP2CFG = 0;
    EP4CFG = 0;
    sync_register();
    EP6CFG = 0;
    sync_register();
    EP8CFG = 0;
    sync_register();
    reset_endpoints();
    USBIRQ = 0xff;
    for (volatile uint16_t delay = 0; delay < 16000; ++delay) {
        /* Give the host time to see the disconnect before reconnecting. */
    }
    USBCS = RENUMERATE;

    for (;;) {
        uint8_t events = USBIRQ;
        if (events & USB_RESET) {
            USBIRQ = USB_RESET;
            configuration = 0;
            reset_endpoints();
        }
        if (events & USB_SUDAV) {
            USBIRQ = USB_SUDAV;
            handle_setup();
        }
        if (configuration) {
            if (!(EP1OUTCS & EP1_BUSY)) {
                uint8_t size = EP1OUTBC;
                if (remaining && (operation == PROGRAM_FLASH || operation == PROGRAM_SRAM))
                    receive_data(size);
                else if (size)
                    accept_command(size);
                EP1OUTBC = 0;
            }
            if (!(EP1INCS & EP1_BUSY))
                send_data();
        }
    }
}
