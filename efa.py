#!/usr/bin/env python3
"""Diagnóstico USB e inicialização em RAM do Cypress EZ-USB FX1."""

import argparse
from contextlib import contextmanager
import ctypes
import errno
from dataclasses import dataclass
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

if sys.platform == "linux":
    import fcntl
    import pwd

USB_SYSFS = Path("/sys/bus/usb/devices")
BOOT_ID = (0x04B4, 0x6473, 0xA001)
SIMPLE_ID = (0x0548, 0x1007, 0x0000)
SIMPLE_DRIVER_SHA256 = "f81eec56ce0f2e50047e8f83c759607fd971f812cb9d1999a3bd5e0b8e1504b0"
CPUCS = 0xE600
RAM_RANGES = ((0x0000, 0x4000), (0xE000, 0xE200))
ROM_BLOCK = 0x8000
BANK_SIZE = 0x2000000
ROM_CAPACITY = 2 * BANK_SIZE
SRAM_CAPACITY = 0x80000


def descriptors(data):
    offset = 0
    while offset < len(data):
        length = data[offset]
        if length < 2 or offset + length > len(data):
            raise ValueError("Descritor USB truncado.")
        yield data[offset:offset + length]
        offset += length


def usb_identity(device_descriptor):
    if len(device_descriptor) < 18 or device_descriptor[:2] != b"\x12\x01":
        raise ValueError("Descritor USB de dispositivo inválido.")
    return struct.unpack_from("<HHH", device_descriptor, 8)


def devices(port=None):
    if port is not None and (not port or not set(port) <= set("0123456789-.")):
        raise ValueError("Use o nome da porta em sysfs, por exemplo 1-3.")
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
    print(f"Porta {port}  USB {vid:04x}:{pid:04x}  revisão {revision:04x}")
    print(f"{node}  ({'visível' if node.exists() else 'fora do ambiente atual'})")
    for item in descriptors(data):
        if item[1] == 4 and len(item) >= 9:
            print(f"  Interface {item[2]}, alternativa {item[3]}, classe {item[5]:02x}")
        if item[1] == 5 and len(item) >= 7:
            kind = ("controle", "isócrono", "bulk", "interrupção")[item[3] & 3]
            size, = struct.unpack_from("<H", item, 4)
            print(f"    Endpoint 0x{item[2]:02x} {kind}, {size & 0x7ff} bytes/pacote")


def read_hex(raw):
    base = 0
    ended = False
    for line_no, line in enumerate(raw.decode("ascii").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if ended or not line.startswith(":"):
            raise ValueError(f"Intel HEX inválido na linha {line_no}.")
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) & 0xff:
            raise ValueError(f"Tamanho ou checksum inválido na linha {line_no}.")
        offset, kind = struct.unpack_from(">HB", record, 1)
        data = record[4:-1]
        if kind == 0:
            yield base + offset, data
        elif kind == 1 and not data and not offset:
            ended = True
        elif kind in (2, 4) and len(data) == 2 and not offset:
            base = int.from_bytes(data, "big") << (4 if kind == 2 else 16)
        else:
            raise ValueError(f"Registro Intel HEX não suportado na linha {line_no}.")
    if not ended:
        raise ValueError("Intel HEX sem registro de fim.")


def read_iic(raw):
    # C2 header followed by big-endian (length, address) records and a reset byte.
    if raw[:1] != b"\xc2" or raw[-5:] != b"\x80\x01\xe6\x00\x00":
        raise ValueError("Esperada imagem Cypress IIC C2 com registro final de reset.")
    offset = 8
    end = len(raw) - 5
    while offset + 4 <= end:
        length, address = struct.unpack_from(">HH", raw, offset)
        offset += 4
        if not 0 < length <= end - offset:
            raise ValueError("Registro IIC truncado ou vazio.")
        yield address, raw[offset:offset + length]
        offset += length
    if offset != end:
        raise ValueError("Imagem IIC truncada.")


def read_simple_driver(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        entry = archive.getinfo("Driver/efasinit.sys")
        if entry.file_size != 11815:
            raise ValueError("Tamanho inesperado de efasinit.sys.")
        driver = archive.read(entry)
    if hashlib.sha256(driver).hexdigest() != SIMPLE_DRIVER_SHA256:
        raise ValueError("Esta versão de efasinit.sys ainda não foi analisada.")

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
            raise ValueError("Instrução inesperada no firmware do EFA Simple.")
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
        raise ValueError("A imagem do EFA ocupa a área do ajuste USB.")
    memory.update(enumerate(helper, 0x1200))


def firmware_chunks(raw, fix_bulk_in=False):
    if raw.startswith(b"PK\x03\x04"):
        records = read_simple_driver(raw)
    elif fix_bulk_in:
        raise ValueError("O ajuste USB exige o pacote Simple 1.0 analisado.")
    elif raw.lstrip().startswith(b":"):
        records = read_hex(raw)
    else:
        records = read_iic(raw)
    memory = {}
    for address, data in records:
        if not any(start <= address < address + len(data) <= end
                   for start, end in RAM_RANGES):
            raise ValueError(f"Registro fora da RAM interna do FX1 em 0x{address:04x}.")
        for offset, byte in enumerate(data, address):
            if memory.setdefault(offset, byte) != byte:
                raise ValueError(f"Dados conflitantes no endereço 0x{offset:04x}.")
    if not all(address in memory for address in range(3)):
        raise ValueError("Imagem sem vetor de reset em 0x0000.")
    if fix_bulk_in:
        fix_simple_bulk_in(memory)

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
        raise ValueError(f"Transferência USB incompleta em 0x{address:04x}.")
    return bytes(buffer)


@contextmanager
def open_device(port, identity):
    attached = list(devices(port))
    if not attached or usb_identity(attached[0][2]) != identity:
        vid, pid, revision = identity
        raise ValueError(f"A porta {port} não contém {vid:04x}:{pid:04x} rev. {revision:04x}.")
    _, node, _ = attached[0]
    if not node.exists():
        raise ValueError(f"{node} está fora do ambiente atual. Execute no Fedora anfitrião.")

    with node.open("r+b", buffering=0) as usb:
        if usb_identity(usb.read(18)) != identity:
            raise ValueError("O dispositivo mudou antes da abertura USB.")
        yield usb.fileno(), node


def boot(port, chunks, expected=None):
    with open_device(port, BOOT_ID) as (fd, node):
        ram_transfer(fd, CPUCS, b"\x01")
        try:
            for address, data in chunks:
                ram_transfer(fd, address, data)
                if ram_transfer(fd, address, bytes(len(data)), read=True) != data:
                    raise ValueError(f"A RAM retornou dados diferentes em 0x{address:04x}.")
        except (OSError, ValueError) as exc:
            raise ValueError(f"{exc} Reconecte o USB para reiniciar o FX1.") from exc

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
                    raise ValueError("O Cypress reapareceu com o ID de inicialização.")
                if expected and actual != expected:
                    raise ValueError("A identidade USB após a inicialização é inesperada.")
                return
        time.sleep(0.2)
    raise ValueError("O FX1 ainda não voltou com um novo endereço USB. Reconecte o cabo.")


def bulk_transfer(fd, endpoint, data):
    buffer = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
    transfer = UsbBulk(endpoint, len(buffer), 2000, ctypes.addressof(buffer))
    try:
        count = usb_ioctl(fd, 3, 2, transfer)
    except OSError as exc:
        raise ValueError(f"Endpoint 0x{endpoint:02x}, {len(data)} bytes: {exc.strerror}") from exc
    if not endpoint & 0x80 and count != len(buffer):
        raise ValueError(f"Envio USB incompleto no endpoint 0x{endpoint:02x} ({count} bytes).")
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
    def __init__(self, fd=None, *, transport=None):
        self.transport = transport if transport is not None else UsbfsTransport(fd)
        self.bank = None
        self.transport.claim()
        self.transport.bulk(0x01, b"\x05")

    def select_bank(self, bank):
        if bank != self.bank:
            self.transport.bulk(0x01, bytes((0x6e, bank, 0, 0, 0, 0)))
            self.bank = bank

    def read_block(self, offset):
        if offset % ROM_BLOCK or not 0 <= offset < ROM_CAPACITY:
            raise ValueError("O endereço deve estar alinhado a 32 KiB dentro dos 64 MiB.")
        bank, index = divmod(offset, BANK_SIZE)
        self.select_bank(bank)
        result = bytearray()
        for relative in (0, ROM_BLOCK // 2):
            word = ((index + relative) // 2).to_bytes(3, "little")
            self.transport.bulk(0x01, b"\x01" + word)
            reply = self.transport.bulk(0x81, bytes(ROM_BLOCK // 2))
            if len(reply) != ROM_BLOCK // 2:
                raise ValueError(f"Resposta de {len(reply)} bytes em 0x{offset + relative:08x}.")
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
                raise ValueError(f"Leitura SRAM incompleta no endereço 0x{offset:05x}.")
            data.extend(reply)
        return data

    def flash_command(self, word, value):
        self.transport.bulk(0x01, b"\x19" + word.to_bytes(3, "little")
                            + value.to_bytes(2, "little"))

    def flash_word(self, word):
        self.transport.bulk(0x01, b"\x1a" + word.to_bytes(3, "little"))
        response = self.transport.bulk(0x81, bytes(64))
        if len(response) != 64:
            raise ValueError(f"Resposta incompleta da flash no endereço 0x{word:06x}.")
        return int.from_bytes(response[:2], "little")

    def flash_ids(self):
        self.select_bank(0)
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

    def program_test_block(self, offset, image):
        if len(image) != ROM_BLOCK or offset % ROM_BLOCK or not 0 <= offset < BANK_SIZE:
            raise ValueError("É necessário um bloco de 32 KiB alinhado no primeiro banco.")
        self.select_bank(0)
        blank = b"\xff" * ROM_BLOCK
        if self.read_block(offset) != blank:
            raise ValueError("O bloco de teste contém dados.")
        ids = self.flash_ids()
        print(f"IDs da flash: {[(hex(maker), hex(model)) for maker, model in ids]}", flush=True)
        if ids != [(0x0089, 0x8816)] * 4:
            raise ValueError("A identificação da flash não confirma a Intel 28F256L30-B.")
        if self.read_block(offset) != blank:
            raise ValueError("O bloco mudou depois de consultar os IDs da flash.")

        block_word = (offset // 2) & ~0xffff
        lanes = (block_word, block_word + 0x1000)
        unlocked = []
        try:
            # Mapping sequence from the two-lane Intel routine in Simple 1.0.
            for word, value in ((0xff0000, 0xd2ff), (0, 0x15ff), (0x10000, 0xd2ff),
                                (0x20000, 0x15ff), (0x150000, 0xe2ff), (0xfe0000, 0x15ff)):
                self.flash_command(word, value)
            for word in lanes:
                self.flash_command(word, 0x50)
                self.flash_lock(word, locked=False)
                unlocked.append(word)
                self.flash_command(word, 0x90)
                try:
                    status = self.flash_word(word + 2)
                finally:
                    self.flash_command(word, 0xff)
                if status & 1:
                    raise ValueError(f"O bloco Intel em 0x{word:06x} continua protegido.")
            print("Bloco Intel desbloqueado, enviando os dados.", flush=True)
            for delta in (0, ROM_BLOCK // 2):
                part = image[delta:delta + ROM_BLOCK // 2]
                if part == blank[:len(part)]:
                    continue
                word = ((offset + delta) // 2).to_bytes(3, "little")
                self.transport.bulk(0x01, b"\x02" + word + b"\x68\x00\x00")
                time.sleep(0.01)
                self.transport.bulk(0x04, interleave(part))
            print("Transferência concluída, lendo de volta.", flush=True)
            time.sleep(0.05)
            for word in lanes:
                self.flash_command(word, 0xff)
            if self.read_block(offset) != image:
                raise ValueError("A leitura de verificação do bloco programado divergiu.")
        except (OSError, ValueError):
            for word in unlocked:
                try:
                    self.flash_lock(word, locked=True)
                    self.flash_command(word, 0xff)
                except (OSError, ValueError):
                    break  # Preserve the error from the failed operation.
            raise
        for word in unlocked:
            self.flash_lock(word, locked=True)
            self.flash_command(word, 0xff)


def gba_title(header):
    return header[0xa0:0xac].rstrip(b"\x00 ").decode("ascii", errors="replace")


def show_header(header):
    if header == b"\xff" * len(header):
        print("Área apagada (0xff).")
        return
    title = gba_title(header)
    code = header[0xac:0xb0].decode("ascii", errors="backslashreplace")
    valid = header[0xb2] == 0x96 and ((-sum(header[0xa0:0xbd]) - 0x19) & 0xff) == header[0xbd]
    print(f"Título {title!r}  código {code!r}  checksum {'válido' if valid else 'inválido'}")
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


def menu_entries(cart, first_block):
    block = first_block
    offset = 0
    save_offset = 0
    for _ in range(65):
        if block == b"\xff" * ROM_BLOCK:
            return
        header = block[:192]
        size = int.from_bytes(header[0xb8:0xba], "little") * ROM_BLOCK
        flag = header[0xbe]
        # The EFA client stores the next ROM immediately after each
        # header's padded length. 0xce continues, 0xcf ends the list.
        if header[0xb2] not in (0x96, 0x97) or flag not in (0xce, 0xcf) or not size:
            raise ValueError(f"Formato de menu EFA não reconhecido em 0x{offset:08x}.")
        if offset + size > ROM_CAPACITY:
            raise ValueError(f"Tamanho inválido na entrada EFA em 0x{offset:08x}.")
        title = gba_title(header)
        save_size = header[0xba] * 0x1000
        if header[0xb2] == 0x96 and (offset or title not in ("EFABoot", "EFANdsBoot")):
            code = header[0xac:0xb0].decode("ascii", errors="replace").strip("\x00 ")
            yield RomEntry(offset, size, title, code, save_offset, save_size)
        offset += size
        save_offset += save_size
        if flag == 0xcf:
            return
        if offset == ROM_CAPACITY:
            break
        block = cart.read_block(offset)
    raise ValueError("A lista de ROMs não termina dentro da flash.")


def roms(cart, first_block):
    for entry in menu_entries(cart, first_block):
        yield entry.offset, entry.size, entry.title


def show_roms(entries):
    found = False
    for offset, size, title in entries:
        found = True
        print(f"0x{offset:08x}  {size:9d} bytes  {title}")
    if not found:
        print("O menu EFA está vazio.")


def export_roms(cart, entries, directory):
    directory.mkdir(parents=True, exist_ok=True)
    names = []
    for offset, size, title in entries:
        name = re.sub(r"[^a-zA-Z0-9._ -]", "_", title).strip(" .") or "GBA"
        target = directory / f"{offset:08x}-{name}.gba"
        if target.exists():
            raise ValueError(f"Já existe {target}.")
        names.append((offset, size, target))
    for offset, size, target in names:
        print(f"Copiando {target.name}", flush=True)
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
        raise ValueError("O tamanho do dump deve ser múltiplo de 32 KiB e até 64 MiB.")
    if target.exists():
        raise ValueError(f"Já existe {target}.")
    with tempfile.NamedTemporaryFile(dir=target.parent) as output:
        for offset in range(0, length, ROM_BLOCK):
            output.write(cart.read_block(offset))
            end = offset + ROM_BLOCK
            if end % (4 * 1024 * 1024) == 0 or end == length:
                print(f"{end / 1024**2:g} de {length / 1024**2:g} MiB lidos", flush=True)
        output.flush()
        os.link(output.name, target)


def read_cart(args):
    with open_device(args.port, SIMPLE_ID) as (fd, _):
        cart = SimpleCart(fd)
        if args.command == "header":
            for offset in args.offset or [0]:
                print(f"Cabeçalho em 0x{offset:08x}")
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


def boot_simple(archive, port):
    if not port:
        attached = list(devices())
        if len(attached) != 1:
            raise ValueError("Conecte um EFA-Linker em modo de inicialização ou indique --port.")
        port = attached[0][0]
    raw = archive.read_bytes()
    chunks = firmware_chunks(raw, fix_bulk_in=True)
    print(f"Carregando o firmware do EFA Simple na porta {port}.", flush=True)
    boot(port, chunks, SIMPLE_ID)
    return port


def verify_simple(archive, port):
    port = boot_simple(archive, port)
    print("Lendo o cabeçalho GBA.", flush=True)
    with open_device(port, SIMPLE_ID) as (fd, _):
        cart = SimpleCart(fd)
        first = cart.read_block(0)
        show_header(first[:192])
        show_roms(roms(cart, first))


def backup_sram(archive, port, output):
    if output.exists():
        raise ValueError(f"Já existe {output}.")
    port = boot_simple(archive, port)
    with open_device(port, SIMPLE_ID) as (fd, _):
        cart = SimpleCart(fd)
        print("Lendo 512 KiB de SRAM duas vezes.", flush=True)
        data = cart.read_sram()
        if data != cart.read_sram():
            raise ValueError("As duas leituras da SRAM retornaram dados diferentes.")
        drop_sudo_for_export()
        with tempfile.NamedTemporaryFile(dir=output.parent) as result:
            result.write(data)
            result.flush()
            os.link(result.name, output)
    print(f"Backup em {output}  SHA-256 {hashlib.sha256(data).hexdigest()}")
    varied = 0
    for offset in range(0, len(data), 0x1000):
        block = data[offset:offset + 0x1000]
        if block != block[:1] * len(block):
            varied += 1
    print(f"Blocos de 4 KiB com dados variados: {varied} de {len(data) // 0x1000}.")


def test_rom(logo):
    if len(logo) != 156:
        raise ValueError("Logo de inicialização GBA incompleto.")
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
        raise ValueError("São necessários os backups de 512 KiB de SRAM e 16 MiB do jogo.")
    with open_device(port, SIMPLE_ID) as (fd, _):
        cart = SimpleCart(fd)
        current = cart.read_sram()
        if current != saves:
            changed = sum(a != b for a, b in zip(current, saves))
            raise ValueError(f"A SRAM atual difere do backup em {changed} bytes.")
        loader = cart.read_block(0)
        entries = list(roms(cart, loader))
        if entries != [(0x28000, len(game), "MEGAMANZERO4")] or gba_title(loader) != "EFABoot":
            raise ValueError("O menu atual difere do cartucho preparado para o teste.")
        offset = 0x28000
        end = offset + len(game)
        for address in (offset, end - ROM_BLOCK):
            start = address - offset
            if cart.read_block(address) != game[start:start + ROM_BLOCK]:
                raise ValueError("A ROM atual difere do backup.")
        if game[0xbe] != 0xce:
            raise ValueError("O fim do menu exigiria alterar o cabeçalho de uma ROM existente.")
        image = test_rom(loader[4:0xa0])
        print(f"Programando um bloco vazio em 0x{end:08x}.", flush=True)
        cart.program_test_block(end, image)
        if cart.read_block(0) != loader or cart.read_block(offset) != game[:ROM_BLOCK]:
            raise ValueError("O menu ou o cabeçalho do jogo original mudou.")
        if cart.read_sram() != saves:
            raise ValueError("A SRAM difere do backup após a gravação.")
        show_roms(roms(cart, loader))
        print("O bloco de teste foi relido byte a byte. A SRAM coincide com o backup.")


def main():
    if sys.platform != "linux":
        sys.exit("A CLI de diagnóstico usa usbfs. Abra efa_manager.py para usar libusb.")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("probe", help="mostrar descritores USB via sysfs")
    probe.add_argument("--port", help="porta USB física conforme sysfs, por exemplo 1-3")
    inspect = commands.add_parser("inspect", help="validar uma imagem FX1 local")
    inspect.add_argument("firmware", type=Path)
    start = commands.add_parser("boot", help="carregar firmware compatível na RAM do FX1")
    start.add_argument("firmware", type=Path)
    start.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    start.add_argument("--fix-bulk-in", action="store_true",
                       help="aplicar o ajuste de pacotes vazios no firmware em RAM")
    header = commands.add_parser("header", help="ler o primeiro cabeçalho GBA da flash")
    header.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    header.add_argument("--offset", action="append", type=lambda value: int(value, 0),
                        help="endereço alinhado a 32 KiB, pode ser informado várias vezes")
    listing = commands.add_parser("list", help="listar ROMs no menu EFA")
    listing.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    export = commands.add_parser("export", help="copiar ROMs do menu EFA para uma pasta")
    export.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    export.add_argument("directory", type=Path)
    dump = commands.add_parser("dump", help="copiar a flash inteira para um arquivo local")
    dump.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    dump.add_argument("--size", type=lambda value: int(value, 0), default=ROM_CAPACITY,
                      help="número de bytes a ler, por padrão 64 MiB")
    dump.add_argument("output", type=Path)
    verify = commands.add_parser("verify", help="inicializar o EFA Simple e ler o cabeçalho")
    verify.add_argument("archive", type=Path)
    verify.add_argument("--port", help="porta USB física conforme sysfs")
    saves = commands.add_parser("sram", help="fazer backup da SRAM de saves do Simple 512")
    saves.add_argument("archive", type=Path)
    saves.add_argument("output", type=Path)
    saves.add_argument("--port", help="porta USB física conforme sysfs")
    program = commands.add_parser("test-write", help="programar uma ROM de teste no bloco vazio")
    program.add_argument("--port", required=True, help="porta USB física conforme sysfs")
    program.add_argument("--sram", required=True, type=Path, help="backup da SRAM")
    program.add_argument("--game", required=True, type=Path, help="backup da ROM existente")
    args = parser.parse_args()

    try:
        if args.command == "probe":
            attached = list(devices(args.port))
            if not attached:
                raise ValueError("Nenhum dispositivo compatível encontrado.")
            for device in attached:
                describe(device)
        elif args.command in ("header", "list", "export", "dump"):
            read_cart(args)
        elif args.command == "verify":
            verify_simple(args.archive, args.port)
        elif args.command == "sram":
            backup_sram(args.archive, args.port, args.output)
        elif args.command == "test-write":
            write_test_rom(args.port, args.sram, args.game)
        else:
            raw = args.firmware.read_bytes()
            chunks = firmware_chunks(raw, getattr(args, "fix_bulk_in", False))
            print(f"SHA-256 {hashlib.sha256(raw).hexdigest()}")
            print(f"Imagem FX1 válida para RAM: {sum(len(data) for _, data in chunks)} bytes.")
            if args.command == "boot":
                if args.fix_bulk_in:
                    print("Ajuste de EP1 IN aplicado à imagem em RAM.")
                expected = SIMPLE_ID if raw.startswith(b"PK\x03\x04") else None
                boot(args.port, chunks, expected)
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        parser.exit(1, f"efa: {exc}\n")


if __name__ == "__main__":
    main()
