"""Local images, menu entries and backups shared by the desktop actions."""

from contextlib import contextmanager
from dataclasses import dataclass
import errno
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import tempfile

from efa import ROM_BLOCK, ROM_CAPACITY, SRAM_CAPACITY, menu_entries


@dataclass(frozen=True)
class Image:
    path: Path
    sram: Path | None = None

    @property
    def label(self):
        return f"Imagem local · {self.path.name}"

    @property
    def has_sram(self):
        return self.sram is not None

    @contextmanager
    def open(self):
        with self.path.open("rb") as image:
            yield ImageReader(image, self.sram.read_bytes if self.sram else None)


class ImageReader:
    def __init__(self, image, read_sram):
        self.image = image
        self.read_sram_file = read_sram
        self.capacity = image.seek(0, os.SEEK_END)
        if self.capacity % ROM_BLOCK or not 0 < self.capacity <= ROM_CAPACITY:
            raise ValueError("A imagem da flash deve ter até 64 MiB e ser múltipla de 32 KiB.")

    def read_block(self, offset):
        self.image.seek(offset)
        data = self.image.read(ROM_BLOCK)
        if len(data) != ROM_BLOCK:
            raise ValueError(f"Imagem da flash truncada em 0x{offset:08x}.")
        return data

    def read_sram(self):
        if self.read_sram_file is None:
            raise ValueError("Selecione uma imagem de SRAM.")
        return self.read_sram_file()


class Demo:
    label = "Demonstração · dados fictícios"
    has_sram = True

    @contextmanager
    def open(self):
        def entry(title, code, blocks, save_blocks, flag):
            item = bytearray(blocks * ROM_BLOCK)
            item[0xa0:0xac] = title.encode().ljust(12, b"\x00")
            item[0xac:0xb0] = code.encode()
            item[0xb2] = 0x96
            item[0xb8:0xba] = blocks.to_bytes(2, "little")
            item[0xba] = save_blocks
            item[0xbd] = (-sum(item[0xa0:0xbd]) - 0x19) & 0xff
            item[0xbe] = flag
            return item

        flash = b"".join((
            entry("EFABoot", "DEMO", 1, 0, 0xce),
            entry("ORBITAL LAB", "TST1", 32, 2, 0xce),
            entry("SIGNAL RUN", "TST2", 12, 0, 0xce),
            entry("NOVA GARDEN", "TST3", 8, 8, 0xcf),
        ))
        ram = bytes(range(256)) * 160
        with io.BytesIO(flash) as image:
            yield ImageReader(image, lambda: ram.ljust(SRAM_CAPACITY, b"\xff"))


def list_roms(reader):
    entries = list(menu_entries(reader, reader.read_block(0)))
    capacity = getattr(reader, "capacity", ROM_CAPACITY)
    if any(entry.offset + entry.size > capacity for entry in entries):
        raise ValueError("Uma ROM do menu ultrapassa o fim da imagem.")
    return entries


def file_name(entry, extension):
    title = re.sub(r"[^a-zA-Z0-9._ -]", "_", entry.title).strip(" .") or "GBA"
    return f"{entry.offset:08x}-{title}.{extension}"


def backup_file(target, parts):
    """Finish the local backup before exposing it at its requested name."""
    if target.exists():
        raise FileExistsError(f"Já existe {target.name}. Escolha outro nome.")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, prefix=".efa-") as output:
        temporary = Path(output.name)
        try:
            for part in parts:
                output.write(part)
            output.close()
            if os.name == "nt":
                temporary.rename(target)  # Windows rename fails if the target exists.
            else:
                try:
                    os.link(temporary, target)
                except OSError as error:
                    if error.errno not in (errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM):
                        raise
                    with temporary.open("rb") as source, target.open("xb") as destination:
                        try:
                            shutil.copyfileobj(source, destination)
                        except BaseException:
                            destination.close()
                            target.unlink()
                            raise
        finally:
            output.close()
            if temporary.exists():
                temporary.unlink()


def verify_selected(reader, entry):
    if entry not in list_roms(reader):
        raise ValueError("O menu mudou. Atualize a lista antes de exportar.")


def dump_rom(source, entry, target, report):
    with source.open() as reader:
        verify_selected(reader, entry)

        def blocks():
            for offset in range(0, entry.size, ROM_BLOCK):
                yield reader.read_block(entry.offset + offset)
                report("Exportando ROM", (offset + ROM_BLOCK) * 100 // entry.size)

        backup_file(target, blocks())
    return target


def verified_sram(reader, report):
    report("Lendo a SRAM", 0)
    sram = reader.read_sram()
    if len(sram) != SRAM_CAPACITY:
        raise ValueError("A SRAM do Simple 512 deve ter 512 KiB.")
    report("Conferindo a segunda leitura", 50)
    if sram != reader.read_sram():
        raise ValueError("As duas leituras da SRAM retornaram dados diferentes.")
    report("SRAM verificada", 100)
    return sram


def dump_sram(source, target, report):
    with source.open() as reader:
        sram = verified_sram(reader, report)
        backup_file(target, (sram,))
    return target, hashlib.sha256(sram).hexdigest()


def dump_save(source, entry, target, report):
    end = entry.save_offset + entry.save_size
    if not entry.save_size or end > SRAM_CAPACITY:
        raise ValueError("A entrada não tem uma faixa de save válida.")
    with source.open() as reader:
        verify_selected(reader, entry)
        sram = verified_sram(reader, report)
        backup_file(target, (sram[entry.save_offset:end],))
    return target
