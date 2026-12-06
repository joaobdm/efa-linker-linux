#!/usr/bin/env python3
"""USB diagnostics and RAM initialization for the Cypress EZ-USB FX1."""

import argparse
from contextlib import contextmanager, suppress
import ctypes
import errno
from dataclasses import dataclass, field
import hashlib
import io
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import time
from zipfile import BadZipFile, ZipFile

from efa_i18n import LANGUAGES, set_language, tr

if sys.platform == "linux":
    import fcntl
    import pwd

USB_SYSFS = Path("/sys/bus/usb/devices")
BOOT_ID = (0x04B4, 0x6473, 0xA001)
SIMPLE_ID = (0x0548, 0x1007, 0x0000)
BUNDLED_ID = (*SIMPLE_ID[:2], 0x0102)
BUNDLED_FIRMWARE = Path(__file__).with_name("firmware") / "fx1.ihx"
SIMPLE_DRIVER_SIZE = 11815
SIMPLE_DRIVER_SHA256 = "f81eec56ce0f2e50047e8f83c759607fd971f812cb9d1999a3bd5e0b8e1504b0"
CPUCS = 0xE600
RAM_RANGES = ((0x0000, 0x4000), (0xE000, 0xE200))
ROM_BLOCK = 0x8000
FLASH_ERASE_GROUP = 0x40000
FLASH_PARAMETER_BLOCK = 0x10000
BANK_SIZE = 0x2000000
ROM_CAPACITY = 2 * BANK_SIZE
SRAM_CAPACITY = 0x80000
ERASED_BLOCK = b"\xff" * ROM_BLOCK
LED_IDLE = b"\x06"  # Green on the EFA Simple.
LED_BUSY = b"\x05"  # Red on the EFA Simple.


def descriptors(data):
    offset = 0
    while offset < len(data):
        length = data[offset]
        if length < 2 or offset + length > len(data):
            raise ValueError(tr("Truncated USB descriptor."))
        yield data[offset:offset + length]
        offset += length


def usb_identity(device_descriptor):
    if len(device_descriptor) < 18 or device_descriptor[:2] != b"\x12\x01":
        raise ValueError(tr("Invalid USB device descriptor."))
    return struct.unpack_from("<HHH", device_descriptor, 8)


def devices(port=None):
    if port is not None and (not port or not set(port) <= set("0123456789-.")):
        raise ValueError(tr("Use the port name from sysfs, such as 1-3."))
    paths = (USB_SYSFS / port,) if port else sorted(USB_SYSFS.glob("[0-9]*"))
    for path in paths:
        try:
            data = (path / "descriptors").read_bytes()
            identity = usb_identity(data)
            bus = int((path / "busnum").read_text())
            number = int((path / "devnum").read_text())
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:
            if exc.errno in (errno.ENODEV, errno.ENXIO):
                continue
            raise
        if port or identity == BOOT_ID:
            yield path.name, Path(f"/dev/bus/usb/{bus:03d}/{number:03d}"), data


def describe(device):
    port, node, data = device
    vid, pid, revision = usb_identity(data)
    print(tr("Port {0}  USB {1:04x}:{2:04x}  revision {3:04x}", port, vid, pid, revision))
    visibility = tr("visible") if node.exists() else tr("unavailable in the current environment")
    print(f"{node}  ({visibility})")
    for item in descriptors(data):
        if item[1] == 4 and len(item) >= 9:
            print(tr("  Interface {0}, alternate setting {1}, class {2:02x}", item[2], item[3], item[5]))
        if item[1] == 5 and len(item) >= 7:
            kind = ("controle", tr("isochronous"), "bulk", tr("interrupt"))[item[3] & 3]
            size, = struct.unpack_from("<H", item, 4)
            print(tr("    Endpoint 0x{0:02x} {1}, {2} bytes per packet", item[2], kind, size & 2047))


def read_hex(raw):
    base = 0
    ended = False
    for line_no, line in enumerate(raw.decode("ascii").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if ended or not line.startswith(":"):
            raise ValueError(tr("Invalid Intel HEX at line {0}.", line_no))
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) & 0xff:
            raise ValueError(tr("Invalid size or checksum at line {0}.", line_no))
        offset, kind = struct.unpack_from(">HB", record, 1)
        data = record[4:-1]
        if kind == 0:
            yield base + offset, data
        elif kind == 1 and not data and not offset:
            ended = True
        elif kind in (2, 4) and len(data) == 2 and not offset:
            base = int.from_bytes(data, "big") << (4 if kind == 2 else 16)
        else:
            raise ValueError(tr("Unsupported Intel HEX record at line {0}.", line_no))
    if not ended:
        raise ValueError(tr("Missing Intel HEX end record."))


def read_iic(raw):
    # C2 header followed by big-endian (length, address) records and a reset byte.
    if raw[:1] != b"\xc2" or raw[-5:] != b"\x80\x01\xe6\x00\x00":
        raise ValueError(tr("Expected a Cypress IIC C2 image with a final reset record."))
    offset = 8
    end = len(raw) - 5
    while offset + 4 <= end:
        length, address = struct.unpack_from(">HH", raw, offset)
        offset += 4
        if not 0 < length <= end - offset:
            raise ValueError(tr("Truncated or empty IIC record."))
        yield address, raw[offset:offset + length]
        offset += length
    if offset != end:
        raise ValueError(tr("Truncated IIC image."))


def read_simple_driver(raw):
    if raw.startswith(b"PK\x03\x04"):
        with ZipFile(io.BytesIO(raw)) as archive:
            entry = archive.getinfo("Driver/efasinit.sys")
            if entry.file_size != SIMPLE_DRIVER_SIZE:
                raise ValueError(tr("Unexpected efasinit.sys file size."))
            driver = archive.read(entry)
    else:
        driver = raw
        if len(driver) != SIMPLE_DRIVER_SIZE:
            raise ValueError(tr("Unexpected efasinit.sys file size."))
    if hashlib.sha256(driver).hexdigest() != SIMPLE_DRIVER_SHA256:
        raise ValueError(tr("This version of efasinit.sys is unsupported."))

    # The verified driver embeds 22-byte records. Its final image starts at
    # file offset 0x8a0, and every data record is sent with the FX1 A0 request.
    for offset in range(0x8a0, 0x20f2, 22):
        length, address, _ = struct.unpack_from("<BxHB", driver, offset)
        yield address, driver[offset + 5:offset + 5 + length]


def fix_simple_bulk_in(memory):
    # EP1INBC=0 queues a zero-length packet. Leave EP1 IN free until
    # the handler has filled the buffer. Bound the ROM and SRAM reads to
    # 256 packets (16 KiB) so the next request gets a fresh reply.
    patches = {
        0x042d: ("90 e6 8f e4 f0", "78 f0 76 ff 00"),  # SRAM read.
        0x0457: ("90 e6 8f e4 f0", "78 f0 76 ff 00"),  # ROM read.
        0x0bdb: ("e5 29 24 fd", "02 12 00 00"),  # EP1 IN ISR entry after saves.
        0x0e29: ("f0", "00"),  # Initialization, suppress empty packet.
    }
    for address, (before, after) in patches.items():
        expected = bytes.fromhex(before)
        if bytes(memory.get(address + i, 0) for i in range(len(expected))) != expected:
            raise ValueError(tr("Unexpected instruction in the EFA Simple firmware."))
        memory.update(enumerate(bytes.fromhex(after), address))

    helper = bytes.fromhex(
        "e5 29"        # MOV A,command
        "b4 01 02"    # CJNE A,#1,test_sram
        "80 03"       # SJMP count_packets
        "b4 03 0e"    # test_sram: CJNE A,#3,acknowledge
        "78 f0"       # MOV R0,#f0
        "e6"          # MOV A,@R0
        "60 09"       # JZ acknowledge
        "16"          # DEC @R0
        "00"          # NOP
        "e5 29"       # MOV A,command
        "24 fd"       # ADD A,#-3
        "02 0b df"    # LJMP original command dispatch
        "90 e6 5f"    # acknowledge: MOV DPTR,#EPIRQ
        "74 04 f0"    # Clear EP1 IN interrupt
        "02 0c 3e"    # LJMP original ISR cleanup and return
    )
    if any(address in memory for address in range(0x1200, 0x1200 + len(helper))):
        raise ValueError(tr("The EFA image overlaps the USB patch area."))
    memory.update(enumerate(helper, 0x1200))


def fix_simple_led(memory):
    # PA0 strobes the bus. PA6 and PA7 select the LED color through commands 05 and 06.
    # The stock strobes write all of IOA, so change them to modify only PA0.
    strobes = (
        0x00d5, 0x00d8, 0x0167, 0x016a, 0x01ef, 0x01f2, 0x0275, 0x0278, 0x02e2, 0x02e5,
        0x0323, 0x0329, 0x032c, 0x0332, 0x0338, 0x033b, 0x0344, 0x0347,
        0x0618, 0x0621, 0x0624, 0x0630, 0x0633, 0x063f, 0x0642,
        0x0d85, 0x0d8b, 0x0d8e, 0x0d94, 0x0d9a, 0x0d9d, 0x0da6, 0x0da9,
        0x0e57, 0x0e5c, 0x0e5f, 0x0e67, 0x0e6a, 0x0e72, 0x0e75, 0x0e90, 0x0e93,
        0x1098, 0x109e, 0x10a1, 0x10aa, 0x10ad, 0x10b6, 0x10b9, 0x1166, 0x116b, 0x116e,
    )
    for address in strobes:
        value = memory.get(address + 2)
        if (memory.get(address) != 0x75 or memory.get(address + 1) != 0x80
                or value not in (0x42, 0x43, 0x82, 0x83)):
            raise ValueError(tr("Unexpected IOA instruction in the EFA Simple firmware."))
        # ORL IOA,#1 or ANL IOA,#fe uses the port's output latch.
        memory.update(enumerate(b"\x43\x80\x01" if value & 1 else b"\x53\x80\xfe", address))


def is_simple_firmware(raw):
    return raw.startswith((b"PK\x03\x04", b"MZ"))


def firmware_chunks(raw, fix_bulk_in=False):
    if is_simple_firmware(raw):
        records = read_simple_driver(raw)
    elif fix_bulk_in:
        raise ValueError(tr("The USB patch requires a verified EFA Simple 1.0 archive or efasinit.sys."))
    elif raw.lstrip().startswith(b":"):
        records = read_hex(raw)
    else:
        records = read_iic(raw)
    memory = {}
    for address, data in records:
        if not any(start <= address < address + len(data) <= end
                   for start, end in RAM_RANGES):
            raise ValueError(tr("Record outside the FX1 internal RAM at 0x{0:04x}.", address))
        for offset, byte in enumerate(data, address):
            if memory.setdefault(offset, byte) != byte:
                raise ValueError(tr("Conflicting data at address 0x{0:04x}.", offset))
    if not all(address in memory for address in range(3)):
        raise ValueError(tr("The image is missing the reset vector at 0x0000."))
    if fix_bulk_in:
        fix_simple_bulk_in(memory)
        fix_simple_led(memory)

    chunks = []
    for address, byte in sorted(memory.items()):
        if chunks:
            start, current = chunks[-1]
            if len(current) < 64 and address == start + len(current):
                current.append(byte)
                continue
        chunks.append((address, bytearray([byte])))
    return chunks


class UsbControl(ctypes.Structure):
    # struct usbdevfs_ctrltransfer from linux/usbdevice_fs.h.
    _fields_ = [
        ("request_type", ctypes.c_uint8),
        ("request", ctypes.c_uint8),
        ("value", ctypes.c_uint16),
        ("index", ctypes.c_uint16),
        ("length", ctypes.c_uint16),
        ("timeout", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
    ]


class UsbBulk(ctypes.Structure):
    _fields_ = [
        ("endpoint", ctypes.c_uint),
        ("length", ctypes.c_uint),
        ("timeout", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


def usb_ioctl(fd, direction, number, argument):
    # Linux usbdevice_fs.h on x86-64 and arm64.
    request = (direction << 30) | (ctypes.sizeof(argument) << 16) | (ord("U") << 8) | number
    return fcntl.ioctl(fd, request, bytearray(bytes(argument)), True)


def ram_transfer(fd, address, data, *, read=False):
    buffer = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
    transfer = UsbControl(0xC0 if read else 0x40, 0xA0, address, 0, len(buffer),
                          1000, ctypes.addressof(buffer))
    count = usb_ioctl(fd, 3, 0, transfer)
    if count != len(buffer):
        raise ValueError(tr("Incomplete USB transfer at 0x{0:04x}.", address))
    return bytes(buffer)


@contextmanager
def open_device(port, identity):
    attached = list(devices(port))
    if not attached or usb_identity(attached[0][2]) != identity:
        vid, pid, revision = identity
        raise ValueError(tr("Device {1:04x}:{2:04x} rev. {3:04x} is unavailable on port {0}.", port, vid, pid, revision))
    _, node, _ = attached[0]
    if not node.exists():
        raise ValueError(tr("{0} is unavailable in this environment. Run the command on the Fedora host.", node))

    with node.open("r+b", buffering=0) as usb:
        if usb_identity(usb.read(18)) != identity:
            raise ValueError(tr("The device changed before USB could open it."))
        yield usb.fileno(), node


def boot(port, chunks, expected=None):
    with open_device(port, BOOT_ID) as (fd, node):
        ram_transfer(fd, CPUCS, b"\x01")
        try:
            for address, data in chunks:
                ram_transfer(fd, address, data)
                if ram_transfer(fd, address, bytes(len(data)), read=True) != data:
                    raise ValueError(tr("RAM readback mismatch at 0x{0:04x}.", address))
        except (OSError, ValueError) as exc:
            raise ValueError(tr("{0} Reconnect USB to reset the FX1.", exc)) from exc

        try:
            ram_transfer(fd, CPUCS, b"\x00")
        except OSError as exc:
            if exc.errno not in (errno.ENODEV, errno.ESHUTDOWN, errno.EIO):
                raise

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        for attached in devices(port):
            if attached[1] != node:
                describe(attached)
                actual = usb_identity(attached[2])
                if actual == BOOT_ID:
                    raise ValueError(tr("The Cypress device reappeared with its boot ID."))
                if expected and actual != expected:
                    raise ValueError(tr("Unexpected USB identity after initialization."))
                return
        time.sleep(0.2)
    raise ValueError(tr("The FX1 has not reappeared at a new USB address. Reconnect the cable."))


def bulk_transfer(fd, endpoint, data):
    buffer = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
    transfer = UsbBulk(endpoint, len(buffer), 2000, ctypes.addressof(buffer))
    try:
        count = usb_ioctl(fd, 3, 2, transfer)
    except OSError as exc:
        raise ValueError(f"Endpoint 0x{endpoint:02x}, {len(data)} bytes: {exc.strerror}") from exc
    if not endpoint & 0x80 and count != len(buffer):
        raise ValueError(tr("Incomplete USB write to endpoint 0x{0:02x} ({1} bytes).", endpoint, count))
    return bytes(buffer[:count])


def deinterleave(data):
    planes = bytearray(len(data))
    mid = len(data) // 2
    planes[0:mid:2] = data[0::4]
    planes[1:mid:2] = data[1::4]
    planes[mid::2] = data[2::4]
    planes[mid + 1::2] = data[3::4]
    return planes


def interleave(data):
    mid = len(data) // 2
    packed = bytearray(len(data))
    packed[0::4], packed[1::4] = data[0:mid:2], data[1:mid:2]
    packed[2::4], packed[3::4] = data[mid::2], data[mid + 1::2]
    return packed


class UsbfsTransport:
    def __init__(self, fd):
        self.fd = fd

    def claim(self):
        usb_ioctl(self.fd, 2, 15, ctypes.c_uint(0))  # USBDEVFS_CLAIMINTERFACE

    def bulk(self, endpoint, data):
        return bulk_transfer(self.fd, endpoint, data)


class SimpleCart:
    def __init__(self, fd=None, *, transport=None, bundled=False):
        self.transport = transport if transport is not None else UsbfsTransport(fd)
        self.bundled = bundled
        self.bank = None
        self.program_banks = set()
        self.transport.claim()
        self.transport.bulk(0x01, LED_IDLE)

    @contextmanager
    def activity(self):
        try:
            self.transport.bulk(0x01, LED_BUSY)
            yield self
        finally:
            # Preserve the result of the transfer if the USB link has gone away.
            with suppress(OSError, ValueError):
                self.transport.bulk(0x01, LED_IDLE)

    def select_bank(self, bank):
        if bank != self.bank:
            self.transport.bulk(0x01, bytes((0x6e, bank, 0, 0, 0, 0)))
            self.bank = bank

    def read_block(self, offset):
        if offset % ROM_BLOCK or not 0 <= offset < ROM_CAPACITY:
            raise ValueError(tr("The address must be 32 KiB aligned and within the 64 MiB range."))
        bank, index = divmod(offset, BANK_SIZE)
        self.select_bank(bank)
        result = bytearray()
        for relative in (0, ROM_BLOCK // 2):
            word = ((index + relative) // 2).to_bytes(3, "little")
            self.transport.bulk(0x01, b"\x01" + word)
            reply = self.transport.bulk(0x81, bytes(ROM_BLOCK // 2))
            if len(reply) != ROM_BLOCK // 2:
                raise ValueError(tr("Received a {0}-byte response at 0x{1:08x}.", len(reply), offset + relative))
            result.extend(deinterleave(reply))
        return result

    def read_sram(self):
        self.select_bank(0)
        data = bytearray()
        for offset in range(0, SRAM_CAPACITY, ROM_BLOCK // 2):
            # Opcode 03 uses byte addresses on the separate SRAM bus.
            self.transport.bulk(0x01, b"\x03" + offset.to_bytes(4, "little"))
            reply = self.transport.bulk(0x81, bytes(ROM_BLOCK // 2))
            if len(reply) != ROM_BLOCK // 2:
                raise ValueError(tr("Incomplete SRAM read at address 0x{0:05x}.", offset))
            data.extend(reply)
        return data

    def write_sram(self, offset, data):
        if (not data or offset % 64 or len(data) % 64
                or not 0 <= offset <= SRAM_CAPACITY - len(data)):
            raise ValueError(tr("SRAM writes require a 64-byte-aligned range."))
        self.select_bank(0)
        for relative in range(0, len(data), ROM_BLOCK // 2):
            address = offset + relative
            command = b"\x04" + address.to_bytes(4, "little")
            self.send_write(command, data[relative:relative + ROM_BLOCK // 2], delay=0.008)

    def send_write(self, command, data, *, delay):
        if self.bundled:
            count = (len(data) // 64).to_bytes(2, "little")
            self.transport.bulk(0x01, command[:5] + count)
            self.transport.bulk(0x01, data)
            if self.transport.bulk(0x81, bytes(1)) != b"\0":
                raise ValueError(tr("The cartridge could not complete the write."))
        else:
            self.transport.bulk(0x01, command)
            time.sleep(delay)
            self.transport.bulk(0x04, data)
            if command[0] == 2:
                # The last OUT packet is acknowledged before flash programming finishes.
                time.sleep(delay)

    def flash_command(self, word, value):
        self.transport.bulk(0x01, b"\x19" + word.to_bytes(3, "little")
                            + value.to_bytes(2, "little"))

    def flash_word(self, word):
        self.transport.bulk(0x01, b"\x1a" + word.to_bytes(3, "little"))
        response = self.transport.bulk(0x81, bytes(64))
        if len(response) != 64:
            raise ValueError(tr("Incomplete flash response at address 0x{0:06x}.", word))
        return int.from_bytes(response[:2], "little")

    def flash_ids(self, bank=0):
        self.select_bank(bank)
        slots = (0, 0x1000, 0x2000, 0x3000)
        try:
            for word in slots:
                self.flash_command(word, 0x90)
            return [(self.flash_word(word), self.flash_word(word + 1)) for word in slots]
        finally:
            for word in slots:
                self.flash_command(word, 0xff)

    def flash_lock(self, word, locked):
        self.flash_command(word, 0x60)
        self.flash_command(word, 0x01 if locked else 0xd0)

    def prepare_flash(self, bank):
        if bank in self.program_banks:
            return
        if self.flash_ids(bank) != [(0x0089, 0x8816)] * 4:
            raise ValueError(tr("Bank {0} was not identified as Intel 28F256L30-B flash.", bank))
        # The two-lane setup used by the Simple 1.0 client.
        for word, value in ((0xff0000, 0xd2ff), (0, 0x15ff), (0x10000, 0xd2ff),
                            (0x20000, 0x15ff), (0x150000, 0xe2ff), (0xfe0000, 0x15ff)):
            self.flash_command(word, value)
        self.program_banks.add(bank)

    @contextmanager
    def unlocked_flash(self, lanes):
        relock = []
        try:
            for word in lanes:
                self.flash_command(word, 0x50)
                self.flash_command(word, 0x90)
                try:
                    if self.flash_word(word + 2) & 1:
                        relock.append(word)
                        self.flash_lock(word, locked=False)
                        self.flash_command(word, 0x90)
                        if self.flash_word(word + 2) & 1:
                            raise ValueError(tr("The Intel block at 0x{0:06x} is still locked.", word))
                finally:
                    self.flash_command(word, 0xff)
            yield
        except (OSError, ValueError):
            self.program_banks.discard(self.bank)
            try:
                for word in lanes:
                    self.flash_command(word, 0xff)
                self.relock_flash(relock)
            except (OSError, ValueError):
                pass  # Preserve the original transfer error.
            raise
        self.relock_flash(relock)

    def relock_flash(self, lanes):
        for word in lanes:
            self.flash_lock(word, locked=True)
            self.flash_command(word, 0xff)

    @staticmethod
    def flash_block_size(index):
        # The bottom parameter blocks of the L30-B are smaller than main blocks.
        return FLASH_PARAMETER_BLOCK if index < FLASH_ERASE_GROUP else 0x20000

    def program_block(self, offset, before, image, *, blank_verified=False):
        """Verify the result, reusing a blank check only from the current USB session."""
        if (len(image) != ROM_BLOCK or len(before) != ROM_BLOCK or offset % ROM_BLOCK
                or not 0 <= offset < ROM_CAPACITY):
            raise ValueError(tr("Flash writes require aligned 32 KiB blocks within the cartridge."))
        blank = before == ERASED_BLOCK
        if blank_verified and not blank:
            raise ValueError(tr("The previously verified block must be erased."))
        if not blank and any((old & new) != new for old, new in zip(before, image)):
            raise ValueError(tr("This change requires erasing a flash sector."))
        if not blank_verified and self.read_block(offset) != before:
            raise ValueError(tr("Block 0x{0:08x} changed before programming.", offset))
        if before == image:
            return
        bank, index = divmod(offset, BANK_SIZE)
        self.select_bank(bank)
        self.prepare_flash(bank)
        block_size = self.flash_block_size(index)
        block_word = index // block_size * block_size // 2
        lanes = (block_word, block_word + 0x1000)
        with self.unlocked_flash(lanes):
            half = ROM_BLOCK // 2
            for delta in (0, half):
                old = before[:half] if blank else interleave(before[delta:delta + half])
                new = interleave(image[delta:delta + half])
                changed = [i for i in range(0, half, 64) if old[i:i + 64] != new[i:i + 64]]
                if not changed:
                    continue
                start, end = changed[0], changed[-1] + 64
                word = (index + delta) // 2 + start // 4
                command = b"\x02" + word.to_bytes(3, "little") + b"\x68\x00\x00"
                self.send_write(command, new[start:end], delay=0.01)
            for word in lanes:
                self.flash_command(word, 0xff)
            if self.read_block(offset) != image:
                raise ValueError(tr("Flash readback mismatch at block 0x{0:08x}.", offset))

    def erase_boot_sector(self, snapshot):
        addresses = range(0, FLASH_PARAMETER_BLOCK, ROM_BLOCK)
        if (len(snapshot) != FLASH_PARAMETER_BLOCK or
                any(self.read_block(address) != snapshot[address:address + ROM_BLOCK]
                    for address in addresses)):
            raise ValueError(tr("The first flash sector changed after the backup."))
        self.prepare_flash(0)
        self.erase_flash_at_word(0)
        if any(self.read_block(address) != ERASED_BLOCK for address in addresses):
            raise ValueError(tr("The first flash sector did not read back as erased."))

    def erase_flash_at_word(self, word):
        lanes = (word, word + 0x1000)
        with self.unlocked_flash(lanes):
            for lane in lanes:
                self.flash_command(lane, 0x20)
                self.flash_command(lane, 0xd0)
            for lane in lanes:
                self.flash_command(lane, 0x70)
                deadline = time.monotonic() + 10
                while True:
                    status = self.flash_word(lane)
                    if status & 0x80:
                        if status & 0x3a:
                            raise ValueError(tr("The flash reported erase error 0x{0:04x}.", status))
                        self.flash_command(lane, 0xff)
                        break
                    if time.monotonic() >= deadline:
                        raise ValueError(tr("Flash erase timed out at 0x{0:06x}.", lane))
                    time.sleep(0.025)

    def erase_flash_group(self, offset, snapshot):
        if (len(snapshot) != FLASH_ERASE_GROUP or offset % FLASH_ERASE_GROUP
                or not 0 <= offset <= ROM_CAPACITY - FLASH_ERASE_GROUP):
            raise ValueError(tr("Erasing requires an aligned 256 KiB group."))
        addresses = range(offset, offset + FLASH_ERASE_GROUP, ROM_BLOCK)
        if any(self.read_block(address) != snapshot[address - offset:address - offset + ROM_BLOCK]
               for address in addresses):
            raise ValueError(tr("Group 0x{0:08x} changed after the backup.", offset))

        bank, index = divmod(offset, BANK_SIZE)
        self.prepare_flash(bank)
        # Probe the erase addresses because an earlier command may already
        # have cleared the next region on the same die.
        block_size = self.flash_block_size(index)
        blank = b"\xff" * block_size
        erased = False
        for delta in range(0, FLASH_ERASE_GROUP, block_size):
            if snapshot[delta:delta + block_size] == blank:
                continue
            if erased and all(self.read_block(address) == ERASED_BLOCK
                              for address in range(offset + delta, offset + delta + block_size, ROM_BLOCK)):
                continue
            self.erase_flash_at_word((index + delta) // 2)
            erased = True
        if any(self.read_block(address) != ERASED_BLOCK for address in addresses):
            raise ValueError(tr("Group 0x{0:08x} did not read back as erased.", offset))

    def program_test_block(self, offset, image):
        self.program_block(offset, ERASED_BLOCK, image)


def gba_title(header):
    return header[0xa0:0xac].rstrip(b"\x00 ").decode("ascii", errors="replace")


def show_header(header):
    if header == b"\xff" * len(header):
        print(tr("Erased area (0xff)."))
        return
    title = gba_title(header)
    code = header[0xac:0xb0].decode("ascii", errors="backslashreplace")
    valid = header[0xb2] == 0x96 and ((-sum(header[0xa0:0xbd]) - 0x19) & 0xff) == header[0xbd]
    print(tr("Title {0!r}  code {1!r}  checksum {2}", title, code, tr("valid") if valid else tr("invalid")))
    for offset in range(0, len(header), 16):
        print(f"{offset:04x}  {header[offset:offset + 16].hex(' ')}")


@dataclass(frozen=True)
class RomEntry:
    offset: int
    size: int
    title: str
    code: str
    save_offset: int
    save_size: int
    # The name in the menu can change independently of the ROM and save.
    menu_name: str = field(default="", compare=False)

    @property
    def display_title(self):
        return self.menu_name or self.title


def menu_records(cart, first_block):
    block = first_block
    offset = 0
    for _ in range(65):
        if block == ERASED_BLOCK:
            return
        header = block[:192]
        size = int.from_bytes(header[0xb8:0xba], "little") * ROM_BLOCK
        flag = header[0xbe]
        # The EFA client stores the next ROM immediately after each
        # header's padded length. 0xce continues, 0xcf ends the list.
        if header[0xb2] not in (0x96, 0x97) or flag not in (0xce, 0xcf) or not size:
            raise ValueError(tr("Unrecognized EFA menu format at 0x{0:08x}.", offset))
        if offset + size > ROM_CAPACITY:
            raise ValueError(tr("Invalid EFA entry size at 0x{0:08x}.", offset))
        yield offset, size, header
        offset += size
        if flag == 0xcf:
            return
        if offset == ROM_CAPACITY:
            break
        block = cart.read_block(offset)
    raise ValueError(tr("The ROM list does not end within the flash."))


def menu_entries(cart, first_block):
    yield from entries_from_records(menu_records(cart, first_block))


def entries_from_records(records):
    save_offset = 0
    for offset, size, header in records:
        title = gba_title(header)
        save_size = header[0xba] * 0x1000
        if header[0xb2] == 0x96 and (offset or title not in ("EFABoot", "EFANdsBoot")):
            code = header[0xac:0xb0].decode("ascii", errors="replace").strip("\x00 ")
            yield RomEntry(offset, size, title, code, save_offset, save_size)
        save_offset += save_size


def roms(cart, first_block):
    for entry in menu_entries(cart, first_block):
        yield entry.offset, entry.size, entry.title


def show_roms(entries):
    found = False
    for offset, size, title in entries:
        found = True
        print(f"0x{offset:08x}  {size:9d} bytes  {title}")
    if not found:
        print(tr("The EFA menu is empty."))


def export_roms(cart, entries, directory):
    directory.mkdir(parents=True, exist_ok=True)
    names = []
    for offset, size, title in entries:
        name = re.sub(r"[^a-zA-Z0-9._ -]", "_", title).strip(" .") or "GBA"
        target = directory / f"{offset:08x}-{name}.gba"
        if target.exists():
            raise ValueError(tr("{0} already exists.", target))
        names.append((offset, size, target))
    for offset, size, target in names:
        print(tr("Copying {0}", target.name), flush=True)
        with tempfile.NamedTemporaryFile(dir=directory) as output:
            for address in range(offset, offset + size, ROM_BLOCK):
                output.write(cart.read_block(address))
            output.flush()
            os.link(output.name, target)


def drop_sudo_for_export():
    # The open USB descriptor stays usable. Export to the caller's files
    # with their permissions and ownership.
    invoking_uid = os.environ.get("SUDO_UID")
    if os.geteuid() == 0 and invoking_uid and invoking_uid != "0":
        user = pwd.getpwuid(int(invoking_uid))
        os.initgroups(user.pw_name, user.pw_gid)
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)


def dump_flash(cart, target, length):
    if length % ROM_BLOCK or not 0 < length <= ROM_CAPACITY:
        raise ValueError(tr("The dump size must be a multiple of 32 KiB and no larger than 64 MiB."))
    if target.exists():
        raise ValueError(tr("{0} already exists.", target))
    with tempfile.NamedTemporaryFile(dir=target.parent) as output:
        for offset in range(0, length, ROM_BLOCK):
            output.write(cart.read_block(offset))
            end = offset + ROM_BLOCK
            if end % (4 * 1024 * 1024) == 0 or end == length:
                print(tr("Read {0:g} of {1:g} MiB", end / 1024 ** 2, length / 1024 ** 2), flush=True)
        output.flush()
        os.link(output.name, target)


def read_cart(args):
    with open_running_cart(args.port) as cart:
        if args.command == "header":
            for offset in args.offset or [0]:
                print(tr("Header at 0x{0:08x}", offset))
                show_header(cart.read_block(offset)[:192])
        elif args.command == "dump":
            drop_sudo_for_export()
            dump_flash(cart, args.output, args.size)
        else:
            entries = roms(cart, cart.read_block(0))
            if args.command == "export":
                # Validate the menu before creating any output files.
                entries = list(entries)
                drop_sudo_for_export()
                export_roms(cart, entries, args.directory)
            else:
                show_roms(entries)


@contextmanager
def open_running_cart(port):
    attached = next(devices(port), None)
    identity = usb_identity(attached[2]) if attached else None
    if identity not in (BUNDLED_ID, SIMPLE_ID):
        identity = BUNDLED_ID
    with open_device(port, identity) as (fd, _), SimpleCart(fd, bundled=identity == BUNDLED_ID).activity() as cart:
        yield cart


def boot_simple(firmware, port):
    if not port:
        attached = list(devices())
        if len(attached) != 1:
            raise ValueError(tr("Connect an EFA-Linker in boot mode or specify --port."))
        port = attached[0][0]
    legacy = firmware is not None
    raw = (firmware or BUNDLED_FIRMWARE).read_bytes()
    chunks = firmware_chunks(raw, fix_bulk_in=legacy)
    print(tr("Loading the EFA Simple firmware on port {0}.", port), flush=True)
    boot(port, chunks, SIMPLE_ID if legacy else BUNDLED_ID)
    return port


def verify_simple(firmware, port):
    port = boot_simple(firmware, port)
    print(tr("Reading the GBA header."), flush=True)
    with open_running_cart(port) as cart:
        first = cart.read_block(0)
        show_header(first[:192])
        show_roms(roms(cart, first))


def backup_sram(firmware, port, output):
    if output.exists():
        raise ValueError(tr("{0} already exists.", output))
    port = boot_simple(firmware, port)
    with open_running_cart(port) as cart:
        print(tr("Reading the 512 KiB of SRAM twice."), flush=True)
        data = cart.read_sram()
        if data != cart.read_sram():
            raise ValueError(tr("The two SRAM reads returned different data."))
        drop_sudo_for_export()
        with tempfile.NamedTemporaryFile(dir=output.parent) as result:
            result.write(data)
            result.flush()
            os.link(result.name, output)
    print(tr("Backup at {0}  SHA-256 {1}", output, hashlib.sha256(data).hexdigest()))
    varied = 0
    for offset in range(0, len(data), 0x1000):
        block = data[offset:offset + 0x1000]
        if block != block[:1] * len(block):
            varied += 1
    print(tr("4 KiB blocks with mixed data: {0} of {1}.", varied, len(data) // 4096))


def test_rom(logo):
    if len(logo) != 156:
        raise ValueError(tr("Incomplete GBA boot logo."))
    rom = bytearray(ROM_BLOCK)
    rom[0:4] = bytes.fromhex("2e 00 00 ea")  # Branch from reset to 0xc0.
    rom[4:0xa0] = logo
    rom[0xa0:0xac] = b"EFA USB TEST"
    rom[0xac:0xb2] = b"EFAT00"
    rom[0xb2] = 0x96
    rom[0xb8] = 1   # One 32 KiB block in the EFA menu.
    rom[0xbd] = (-sum(rom[0xa0:0xbd]) - 0x19) & 0xff
    rom[0xbe] = 0xcf
    # ARM7TDMI homebrew. Set GBA mode 3, fill VRAM with green, then loop.
    code = bytes.fromhex("0103a0e3 1c109fe5 b010c0e1 0604a0e3 14109fe5 4b2ca0e3 "
                         "041080e4 012052e2 fcffff1a feffffea 03040000 e003e003")
    rom[0xc0:0xc0 + len(code)] = code
    rom[0xc0 + len(code):] = b"\xff" * (len(rom) - 0xc0 - len(code))
    return rom


def write_test_rom(port, sram_path, game_path):
    saves = sram_path.read_bytes()
    game = game_path.read_bytes()
    if len(saves) != SRAM_CAPACITY or len(game) != 0x1000000:
        raise ValueError(tr("The 512 KiB SRAM backup and 16 MiB game backup are required."))
    with open_device(port, SIMPLE_ID) as (fd, _), SimpleCart(fd).activity() as cart:
        current = cart.read_sram()
        if current != saves:
            changed = sum(a != b for a, b in zip(current, saves))
            raise ValueError(tr("Current SRAM differs from the backup by {0} bytes.", changed))
        loader = cart.read_block(0)
        entries = list(roms(cart, loader))
        if entries != [(0x28000, len(game), "MEGAMANZERO4")] or gba_title(loader) != "EFABoot":
            raise ValueError(tr("The current menu differs from the cartridge prepared for the test."))
        offset = 0x28000
        end = offset + len(game)
        for address in (offset, end - ROM_BLOCK):
            start = address - offset
            if cart.read_block(address) != game[start:start + ROM_BLOCK]:
                raise ValueError(tr("The current ROM differs from the backup."))
        if game[0xbe] != 0xce:
            raise ValueError(tr("Extending the menu would require changing an existing ROM header."))
        image = test_rom(loader[4:0xa0])
        print(tr("Programming an empty block at 0x{0:08x}.", end), flush=True)
        cart.program_test_block(end, image)
        if cart.read_block(0) != loader or cart.read_block(offset) != game[:ROM_BLOCK]:
            raise ValueError(tr("The menu or original game header changed."))
        if cart.read_sram() != saves:
            raise ValueError(tr("SRAM differs from the backup after programming."))
        show_roms(roms(cart, loader))
        print(tr("The test block passed byte-for-byte readback. SRAM matches the backup."))


def main():
    language = argparse.ArgumentParser(add_help=False)
    language.add_argument("--language", choices=LANGUAGES, default="en")
    options, _ = language.parse_known_args()
    set_language(options.language)
    if sys.platform != "linux":
        sys.exit(tr("The diagnostic CLI uses usbfs. Run efa_manager.py to use libusb."))
    parser = argparse.ArgumentParser(description=tr(__doc__))
    parser.add_argument("--language", choices=LANGUAGES, default="en", help=tr("language for diagnostic output"))
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("probe", help=tr("show USB descriptors through sysfs"))
    probe.add_argument("--port", help=tr("physical USB port from sysfs, such as 1-3"))
    inspect = commands.add_parser("inspect", help=tr("validate a local FX1 image"))
    inspect.add_argument("firmware", type=Path)
    start = commands.add_parser("boot", help=tr("load compatible firmware into FX1 RAM"))
    start.add_argument("firmware", type=Path)
    start.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    start.add_argument("--fix-bulk-in", action="store_true",
                       help=tr("apply the empty-packet fix to the firmware in RAM"))
    header = commands.add_parser("header", help=tr("read the first GBA header from flash"))
    header.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    header.add_argument("--offset", action="append", type=lambda value: int(value, 0),
                        help=tr("32 KiB-aligned address. May be specified multiple times."))
    listing = commands.add_parser("list", help=tr("list ROMs in the EFA menu"))
    listing.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    export = commands.add_parser("export", help=tr("copy ROMs from the EFA menu to a folder"))
    export.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    export.add_argument("directory", type=Path)
    dump = commands.add_parser("dump", help=tr("copy the entire flash to a local file"))
    dump.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    dump.add_argument("--size", type=lambda value: int(value, 0), default=ROM_CAPACITY,
                      help=tr("number of bytes to read, default 64 MiB"))
    dump.add_argument("output", type=Path)
    verify = commands.add_parser("verify", help=tr("initialize the EFA Simple and read its header"))
    verify.add_argument("firmware", type=Path, nargs="?", help=tr("optional EFA Simple 1.0 ZIP or efasinit.sys"))
    verify.add_argument("--port", help=tr("physical USB port from sysfs"))
    saves = commands.add_parser("sram", help=tr("back up the Simple 512 save SRAM"))
    saves.add_argument("firmware", type=Path, nargs="?", help=tr("optional EFA Simple 1.0 ZIP or efasinit.sys"))
    saves.add_argument("output", type=Path)
    saves.add_argument("--port", help=tr("physical USB port from sysfs"))
    program = commands.add_parser("test-write", help=tr("program a test ROM into the empty block"))
    program.add_argument("--port", required=True, help=tr("physical USB port from sysfs"))
    program.add_argument("--sram", required=True, type=Path, help=tr("SRAM backup"))
    program.add_argument("--game", required=True, type=Path, help=tr("existing ROM backup"))
    args = parser.parse_args()

    try:
        if args.command == "probe":
            attached = list(devices(args.port))
            if not attached:
                raise ValueError(tr("No compatible device found."))
            for device in attached:
                describe(device)
        elif args.command in ("header", "list", "export", "dump"):
            read_cart(args)
        elif args.command == "verify":
            verify_simple(args.firmware, args.port)
        elif args.command == "sram":
            backup_sram(args.firmware, args.port, args.output)
        elif args.command == "test-write":
            write_test_rom(args.port, args.sram, args.game)
        else:
            raw = args.firmware.read_bytes()
            chunks = firmware_chunks(raw, getattr(args, "fix_bulk_in", False))
            print(f"SHA-256 {hashlib.sha256(raw).hexdigest()}")
            print(tr("Valid FX1 RAM image: {0} bytes.", sum((len(data) for _, data in chunks))))
            if args.command == "boot":
                if args.fix_bulk_in:
                    print(tr("The EP1 IN fix was applied to the RAM image."))
                expected = SIMPLE_ID if is_simple_firmware(raw) else None
                boot(args.port, chunks, expected)
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        parser.exit(1, f"efa: {exc}\n")


if __name__ == "__main__":
    main()
