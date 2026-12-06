"""Local images, menu entries and backups shared by the desktop actions."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import errno
import hashlib
import io
from itertools import count
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
from zipfile import BadZipFile, ZipFile

from efa import (
    ERASED_BLOCK, FLASH_ERASE_GROUP, FLASH_PARAMETER_BLOCK, ROM_BLOCK, ROM_CAPACITY, SRAM_CAPACITY,
    entries_from_records, gba_title, menu_records,
)
from efa_i18n import tr

MAX_GBA_SIZE = 32 * 1024**2
MENU_NAMES_OFFSET = 0x7800
MENU_NAME_SIZE = 32
MAX_GAME_NAME_LENGTH = MENU_NAME_SIZE - 1
MENU_MAX_GAMES = 64
BOOT_MENU_SIZE = 5 * ROM_BLOCK
BUNDLED_MENU = Path(__file__).with_name("firmware") / "menu.rom"
PREVIOUS_MENU_SIZE = 2364
PREVIOUS_MENU_SHA256 = "340921ddccbce48477735a86d2f251f9402b7c796ee385e9c00a9d4673cce972"
GBA_LOGO_SHA256 = "08a0153cfd6b0ea54b938f7d209933fa849da0d56f5a34c481060c9ff2fad818"


class OccupiedFlash(ValueError):
    pass


class InvalidTransfer(ValueError):
    pass


@dataclass(frozen=True)
class Image:
    path: Path
    sram: Path | None = None

    @property
    def label(self):
        return tr("Local image · {0}", self.path.name)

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
            raise ValueError(tr("The flash image must be a multiple of 32 KiB and no larger than 64 MiB."))

    def read_block(self, offset):
        self.image.seek(offset)
        data = self.image.read(ROM_BLOCK)
        if len(data) != ROM_BLOCK:
            raise ValueError(tr("Truncated flash image at 0x{0:08x}.", offset))
        return data

    def read_sram(self):
        if self.read_sram_file is None:
            raise ValueError(tr("Select an SRAM image."))
        return self.read_sram_file()


class Demo:
    has_sram = True

    @property
    def label(self):
        return tr("Demo · sample data")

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
    loader = reader.read_block(0)
    entries = entries_with_names(loader, list(menu_records(reader, loader)))
    capacity = getattr(reader, "capacity", ROM_CAPACITY)
    if any(entry.offset + entry.size > capacity for entry in entries):
        raise ValueError(tr("A ROM in the menu extends past the end of the image."))
    return entries


def entries_with_names(loader, records):
    entries = list(entries_from_records(records))
    if not supports_menu_names(loader):
        return entries

    names = {}
    for index, (offset, _, _) in enumerate(records[1:]):
        name = menu_name_slot(loader, index).split(b"\x00", 1)[0].rstrip(b" \xff")
        if name and 0x20 <= name[0] <= 0x7e:
            names[offset] = name.decode("ascii", errors="replace").strip()
    return [replace(entry, menu_name=names.get(entry.offset, "")) for entry in entries]


def file_name(entry, extension):
    title = re.sub(r"[^a-zA-Z0-9._ -]", "_", entry.display_title).strip(" .") or "GBA"
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|(?:COM|LPT)[1-9])(?:\..*)?", title, re.IGNORECASE):
        title = f"_{title}"
    return f"{title}.{extension}"


def backup_file(target, parts):
    """Finish the local backup before exposing it at its requested name."""
    if target.exists():
        raise FileExistsError(tr("{0} already exists. Choose a different name.", target.name))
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
        raise ValueError(tr("The menu changed. Refresh the list and try again."))


def dump_rom(source, entry, target, report):
    with source.open() as reader:
        verify_selected(reader, entry)

        def blocks():
            for offset in range(0, entry.size, ROM_BLOCK):
                yield reader.read_block(entry.offset + offset)
                report(tr("Exporting ROM"), (offset + ROM_BLOCK) * 100 // entry.size)

        backup_file(target, blocks())
    return target


def verified_sram(reader, report, *, start=0, end=100):
    report(tr("Reading SRAM"), start)
    sram = reader.read_sram()
    if len(sram) != SRAM_CAPACITY:
        raise ValueError(tr("The Simple 512 must have 512 KiB of SRAM."))
    report(tr("Checking the second read"), (start + end) // 2)
    if sram != reader.read_sram():
        raise ValueError(tr("The two SRAM reads returned different data."))
    report(tr("SRAM verified"), end)
    return sram


def dump_sram(source, target, report):
    with source.open() as reader:
        sram = verified_sram(reader, report)
        backup_file(target, (sram,))
    return target, hashlib.sha256(sram).hexdigest()


def dump_save(source, entry, target, report):
    end = entry.save_offset + entry.save_size
    if not entry.save_size or end > SRAM_CAPACITY:
        raise ValueError(tr("The entry does not have a valid save range."))
    with source.open() as reader:
        verify_selected(reader, entry)
        sram = verified_sram(reader, report)
        backup_file(target, (sram[entry.save_offset:end],))
    return target


def preserve_backup(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"{stamp}-{name}"
    for sequence in count(1):
        try:
            backup_file(target, (data,))
        except FileExistsError:
            target = folder / f"{stamp}-{sequence}-{name}"
        else:
            return target


def restore_save(source, entry, input_file, backup_folder, report):
    end = entry.save_offset + entry.save_size
    if not entry.save_size or end > SRAM_CAPACITY:
        raise ValueError(tr("The entry does not have a valid save range."))
    with input_file.open("rb") as file:
        data = file.read(SRAM_CAPACITY + 1)
    if len(data) > entry.save_size:
        padding = data[entry.save_size:]
        if len(data) > SRAM_CAPACITY or padding not in (b"\x00" * len(padding), b"\xff" * len(padding)):
            raise InvalidTransfer(tr("This save file is too large for the selected game."))
        data = data[:entry.save_size]
    if len(data) != entry.save_size and len(data) != 512:
        raise InvalidTransfer(tr("The save file size is incompatible with the selected game."))
    with source.open() as reader:
        verify_selected(reader, entry)
        if len(data) != entry.save_size and reader.read_block(entry.offset)[0xbc] != 2:
            raise InvalidTransfer(tr("The save file size is incompatible with the selected game."))
        original = verified_sram(reader, report, end=50)
        start = entry.save_offset
        data += original[start + len(data):end]
        return update_save(reader, start, data, original, backup_folder, "import", report)


def remove_save(source, entry, backup_folder, report):
    if not entry.save_size or entry.save_offset + entry.save_size > SRAM_CAPACITY:
        raise ValueError(tr("The entry does not have a valid save range."))
    with source.open() as reader:
        verify_selected(reader, entry)
        original = verified_sram(reader, report, end=50)
        return update_save(reader, entry.save_offset, b"\xff" * entry.save_size, original,
                           backup_folder, "removal", report)


def write_verified_sram(reader, start, data, original):
    reader.write_sram(start, data)
    if reader.read_sram() != original[:start] + data + original[start + len(data):]:
        raise ValueError(tr("SRAM readback mismatch."))


def update_save(reader, start, data, original, backup_folder, action, report):
    previous = original[start:start + len(data)]
    if data == previous:
        return None
    backup = preserve_backup(backup_folder, f"sram-before-save-{action}.bin", original)
    report(tr("Writing and verifying the save"), 60)
    try:
        write_verified_sram(reader, start, data, original)
    except (OSError, ValueError) as error:
        try:
            write_verified_sram(reader, start, previous, original)
            result = tr("The original SRAM was verified after restoring the save range.")
        except (OSError, ValueError):
            result = tr("Automatic recovery could not be verified.")
        raise ValueError(tr("{0} {1} Backup at {2}.", error, result, backup)) from error
    return backup


def prepare_rom(data, loader):
    if (not 192 <= len(data) <= MAX_GBA_SIZE or data[0xb2] != 0x96
            or data[4:0xa0] != loader[4:0xa0]
            or data[0xbd] != (-sum(data[0xa0:0xbd]) - 0x19) & 0xff):
        raise InvalidTransfer(tr("Choose a valid Game Boy Advance game of up to 32 MiB."))
    if re.search(rb"FLASH(?:512|1M)?_V[0-9]{3}", data):
        raise InvalidTransfer(tr("This game uses an unsupported save type."))
    if re.search(rb"EEPROM_V[0-9]{3}", data):
        save_type, save_size = 2, 8192
    elif re.search(rb"SRAM(?:_F)?_V[0-9]{3}", data):
        save_type, save_size = 1, 32 * 1024
    else:
        save_type, save_size = 0, 0

    blocks = (len(data) + ROM_BLOCK - 1) // ROM_BLOCK
    image = bytearray(data)
    image.extend(b"\xff" * (blocks * ROM_BLOCK - len(image)))
    image[0xb5] &= 0x3f
    image[0xb8:0xba] = blocks.to_bytes(2, "little")
    image[0xba:0xbd] = bytes((save_size // 4096, 0, save_type))
    image[0xbd] = (-sum(image[0xa0:0xbd]) - 0x19) & 0xff
    image[0xbe] = 0xcf
    return image, save_size


def read_input_rom(input_file):
    if input_file.suffix.lower() == ".zip":
        try:
            with ZipFile(input_file) as archive:
                candidates = [item for item in archive.infolist()
                              if not item.is_dir() and Path(item.filename).suffix.lower() == ".gba"]
                if len(candidates) != 1 or candidates[0].file_size > MAX_GBA_SIZE:
                    raise InvalidTransfer(tr("Choose a ZIP containing one .gba game of up to 32 MiB."))
                with archive.open(candidates[0]) as file:
                    return file.read(MAX_GBA_SIZE + 1)
        except (BadZipFile, RuntimeError) as error:
            raise InvalidTransfer(tr("Could not open the ZIP. Choose another file.")) from error
    with input_file.open("rb") as file:
        return file.read(MAX_GBA_SIZE + 1)


def reuse_flash_group(reader, group, snapshot, tail, end):
    neighbors = {}
    for relative in range(0, FLASH_ERASE_GROUP, ROM_BLOCK):
        address = group + relative
        original = snapshot[relative:relative + ROM_BLOCK]
        if not tail <= address < end and original != ERASED_BLOCK:
            neighbors[address] = original
    try:
        reader.erase_flash_group(group, snapshot)
        for address, original in neighbors.items():
            reader.program_block(address, ERASED_BLOCK, original)
    except (OSError, ValueError) as error:
        if neighbors:
            try:
                for address, original in neighbors.items():
                    current = reader.read_block(address)
                    if current != original:
                        reader.program_block(address, current, original)
            except (OSError, ValueError) as recovery_error:
                raise ValueError(
                    tr("{0} Restoration of neighboring blocks could not be verified. {1}", error, recovery_error)
                ) from error
        raise


def read_flash(reader, start, end):
    return b"".join(reader.read_block(address) for address in range(start, end, ROM_BLOCK))


def rewrite_flash_group(reader, group, before, after):
    if any(old & new != new for old, new in zip(before, after)):
        if group == 0 and before[FLASH_PARAMETER_BLOCK:] == after[FLASH_PARAMETER_BLOCK:]:
            reader.erase_boot_sector(before[:FLASH_PARAMETER_BLOCK])
            before = read_flash(reader, 0, FLASH_ERASE_GROUP)
        else:
            reader.erase_flash_group(group, before)
            before = b"\xff" * FLASH_ERASE_GROUP
    for start in range(0, FLASH_ERASE_GROUP, ROM_BLOCK):
        old = before[start:start + ROM_BLOCK]
        new = after[start:start + ROM_BLOCK]
        if old != new:
            reader.program_block(group + start, old, new)


def bundled_menu_matches(loader):
    if loader[0xa0:0xb0] != b"EFABoot\0\0\0\0\0EFAM":
        return False
    template = BUNDLED_MENU.read_bytes()
    if loader[:4] != template[:4]:
        return False
    return (loader[0xc0:len(template)] == template[0xc0:]
            or hashlib.sha256(loader[0xc0:PREVIOUS_MENU_SIZE]).hexdigest() == PREVIOUS_MENU_SHA256)


def gba_boot_logo(header):
    logo = header[4:0xa0]
    return logo if hashlib.sha256(logo).hexdigest() == GBA_LOGO_SHA256 else None


def build_boot_menu(logo):
    template = BUNDLED_MENU.read_bytes()
    if not 192 < len(template) <= MENU_NAMES_OFFSET:
        raise ValueError(tr("The bundled GBA menu has an invalid size."))
    if logo is None or hashlib.sha256(logo).hexdigest() != GBA_LOGO_SHA256:
        raise InvalidTransfer(tr("The GBA boot header is missing. Upload a valid GBA game to create the menu."))
    loader = bytearray(template.ljust(BOOT_MENU_SIZE, b"\xff"))
    loader[4:0xa0] = logo
    loader[0xa0:0xb2] = b"EFABoot\0\0\0\0\0EFAM00"
    loader[0xb2] = 0x96
    loader[0xb5] = 0xc0
    loader[0xb8:0xba] = (BOOT_MENU_SIZE // ROM_BLOCK).to_bytes(2, "little")
    loader[0xbd] = (-sum(loader[0xa0:0xbd]) - 0x19) & 0xff
    loader[0xbe] = 0xcf
    loader[MENU_NAMES_OFFSET:ROM_BLOCK] = bytes(ROM_BLOCK - MENU_NAMES_OFFSET)
    return bytes(loader)


def supports_menu_names(loader):
    # EFABoot V1.0 copies the name table to RAM before rendering the game list.
    return (bundled_menu_matches(loader) or (gba_title(loader) == "EFABoot"
            and loader[0x584:0x594] == bytes.fromhex("174a184980231b01101c1a1c03f01afd")
            and loader[0x5e8:0x5ec] == b"\x00\x78\x00\x08"))


def encoded_menu_name(header):
    title = gba_title(header).split("\x00", 1)[0].encode("ascii", errors="replace").strip()
    title = bytes(char if 0x20 <= char <= 0x7e else 0x20 for char in title).strip()
    if not title:
        title = b"GBA"
    return title.ljust(MENU_NAME_SIZE, b"\x00")


def menu_name_slot(loader, index):
    start = MENU_NAMES_OFFSET + index * MENU_NAME_SIZE
    return loader[start:start + MENU_NAME_SIZE]


def boot_menu_names(loader, records):
    names = []
    for index, (_, _, header) in enumerate(records[1:]):
        name = menu_name_slot(loader, index)
        if not name.split(b"\x00", 1)[0].strip(b" \xff"):
            name = encoded_menu_name(header)
        names.append(name)
    return names


def apply_menu_names(loader, names, previous_count):
    if not supports_menu_names(loader):
        return loader
    end = MENU_NAMES_OFFSET + max(len(names), previous_count) * MENU_NAME_SIZE
    return (loader[:MENU_NAMES_OFFSET]
            + b"".join(names).ljust(end - MENU_NAMES_OFFSET, b"\x00") + loader[end:])


def boot_group_with_names(reader, loader, updated):
    before = read_flash(reader, 0, FLASH_ERASE_GROUP)
    if before[:ROM_BLOCK] != loader:
        raise ValueError(tr("The menu changed during the name update."))
    return before, updated + before[ROM_BLOCK:]


def update_boot_menu(reader, loader, updated, backup_folder, report):
    if updated == loader:
        return None
    before, after = boot_group_with_names(reader, loader, updated)
    backup = preserve_backup(backup_folder, "flash-00000000-before-menu-update.bin", before)
    report(tr("Writing and verifying the GBA menu"), 96)
    try:
        rewrite_flash_group(reader, 0, before, after)
        if read_flash(reader, 0, FLASH_ERASE_GROUP) != after:
            raise ValueError(tr("Menu readback mismatch."))
    except (OSError, ValueError) as error:
        try:
            rewrite_flash_group(reader, 0, read_flash(reader, 0, FLASH_ERASE_GROUP), before)
            if read_flash(reader, 0, FLASH_ERASE_GROUP) != before:
                raise ValueError(tr("Original menu readback mismatch."))
        except (OSError, ValueError) as recovery:
            raise ValueError(tr("{0} Menu restoration could not be verified. {1} Backup at {2}.", error, recovery, backup)) from error
        raise ValueError(tr("{0} The original menu was restored. Backup at {1}.", error, backup)) from error
    return backup


def repair_menu_names(source, backup_folder, report):
    with source.open() as reader:
        loader = reader.read_block(0)
        if not supports_menu_names(loader):
            raise InvalidTransfer(tr("Name repair requires a supported GBA menu."))
        records = list(menu_records(reader, loader))
        names = boot_menu_names(loader, records)
        updated = apply_menu_names(loader, names, len(names))
        return save_menu_names(reader, loader, updated, backup_folder, report)


def save_menu_names(reader, loader, updated, backup_folder, report):
    if updated == loader:
        return None
    sram = verified_sram(reader, report, end=35)
    preserve_backup(backup_folder, "sram-before-menu-update.bin", sram)
    backup = update_boot_menu(reader, loader, updated, backup_folder, report)
    if reader.read_sram() != sram:
        raise ValueError(tr("SRAM differs after updating game names. Backups at {0}.", backup_folder))
    return backup


def rename_rom(source, entry, name, backup_folder, report):
    normalized = unicodedata.normalize("NFD", name.strip())
    title = "".join(char for char in normalized if not unicodedata.combining(char)).strip().upper()
    if len(title) > MAX_GAME_NAME_LENGTH or not re.fullmatch(r"[A-Z0-9 .-]+", title):
        raise InvalidTransfer(tr(
            "Use up to {0} characters with letters, numbers, spaces, hyphens, or periods.",
            MAX_GAME_NAME_LENGTH,
        ))
    with source.open() as reader:
        report(tr("Reading the cartridge menu"), 0)
        loader = reader.read_block(0)
        if not supports_menu_names(loader):
            raise InvalidTransfer(tr("Install the GBA menu in Advanced to rename games."))
        records = list(menu_records(reader, loader))
        if entry not in entries_with_names(loader, records):
            raise InvalidTransfer(tr("The game list changed. Refresh it and try again."))
        index = next(i for i, (offset, _, _) in enumerate(records[1:]) if offset == entry.offset)
        start = MENU_NAMES_OFFSET + index * MENU_NAME_SIZE
        name_bytes = title.encode("ascii").ljust(MENU_NAME_SIZE, b"\x00")
        updated = loader[:start] + name_bytes + loader[start + MENU_NAME_SIZE:]
        backup = save_menu_names(reader, loader, updated, backup_folder, report)
        return entries_with_names(updated, records), backup


def remove_rom(source, entry, backup_folder, report):
    with source.open() as reader:
        loader = reader.read_block(0)
        if gba_title(loader) != "EFABoot":
            raise InvalidTransfer(tr("Removing games requires an EFABoot menu on this cartridge."))
        entries = list_roms(reader)
        if entry not in entries:
            raise InvalidTransfer(tr("The game list changed. Refresh it and try again."))
        records = list(menu_records(reader, loader))
        index = next(i for i, (offset, _, _) in enumerate(records) if offset == entry.offset)
        last_offset, last_size, _ = records[-1]
        old_end = last_offset + last_size
        used_sram = sum(header[0xba] * 4096 for _, _, header in records)
        if used_sram > SRAM_CAPACITY:
            raise ValueError(tr("The saves exceed the cartridge capacity."))
        has_following = index < len(records) - 1
        start = entry.offset if has_following else records[index - 1][0]
        group_start = start // FLASH_ERASE_GROUP * FLASH_ERASE_GROUP
        snapshot_end = old_end if has_following else start + ROM_BLOCK
        group_end = (snapshot_end + FLASH_ERASE_GROUP - 1) // FLASH_ERASE_GROUP * FLASH_ERASE_GROUP

        report(tr("Backing up the affected games"), 0)
        snapshot = bytearray()
        for group in range(group_start, group_end, FLASH_ERASE_GROUP):
            snapshot.extend(read_flash(reader, group, group + FLASH_ERASE_GROUP))
            report(tr("Backing up the affected games"),
                   (group + FLASH_ERASE_GROUP - group_start) * 25 // (group_end - group_start))
        original_sram = verified_sram(reader, report, start=25, end=35)
        # The cartridge menu stores contiguous games and assigns saves in that order.
        # Old bytes beyond the changed menu can be reclaimed by the next upload.
        after = bytearray(snapshot)
        if has_following:
            after[start - group_start:old_end - entry.size - group_start] = (
                snapshot[start + entry.size - group_start:old_end - group_start]
            )
            after[last_offset - entry.size - group_start + 0xbe] = 0xcf
            changed_end = old_end - entry.size
        else:
            after[start - group_start + 0xbe] = 0xcf
            changed_end = start + ROM_BLOCK

        sram_start = entry.save_offset
        new_sram = (original_sram[sram_start + entry.save_size:used_sram]
                    + b"\xff" * entry.save_size)
        previous_sram = original_sram[sram_start:used_sram]
        expected = [replace(item, offset=item.offset - entry.size,
                            save_offset=item.save_offset - entry.save_size)
                    if item.offset > entry.offset else item for item in entries if item != entry]
        backups = [preserve_backup(backup_folder, f"flash-{group_start:08x}-before-rom-removal.bin", snapshot),
                   preserve_backup(backup_folder, "sram-before-rom-removal.bin", original_sram)]
        menu_change = None
        if supports_menu_names(loader):
            names = boot_menu_names(loader, records)
            previous_count = len(names)
            del names[index - 1]
            updated_loader = apply_menu_names(loader, names, previous_count)
            if updated_loader != loader:
                if group_start == 0:
                    after[MENU_NAMES_OFFSET:ROM_BLOCK] = updated_loader[MENU_NAMES_OFFSET:]
                else:
                    menu_change = boot_group_with_names(reader, loader, updated_loader)
                    backups.append(preserve_backup(backup_folder, "flash-00000000-before-menu-update.bin",
                                                   menu_change[0]))
        if group_end < old_end:
            report(tr("Backing up the selected game"), 35)
            removed = read_flash(reader, entry.offset, old_end)
            backups.append(preserve_backup(backup_folder, file_name(entry, "gba"), removed))
        rewritten = []
        sram_attempted = False

        try:
            for group in range(group_start, changed_end, FLASH_ERASE_GROUP):
                relative = group - group_start
                before = snapshot[relative:relative + FLASH_ERASE_GROUP]
                desired = after[relative:relative + FLASH_ERASE_GROUP]
                if before == desired:
                    continue
                report(tr("Reorganizing the menu"), 45 + relative * 45 // (changed_end - group_start))
                rewritten.append((group, before))
                rewrite_flash_group(reader, group, before, desired)
            if menu_change:
                rewritten.append((0, menu_change[0]))
                rewrite_flash_group(reader, 0, *menu_change)
            if new_sram != previous_sram:
                sram_attempted = True
                report(tr("Reorganizing and verifying the saves"), 95)
                write_verified_sram(reader, sram_start, new_sram, original_sram)
            elif reader.read_sram() != original_sram:
                raise ValueError(tr("SRAM differs after changing the menu."))
            result = list_roms(reader)
            if result != expected:
                raise ValueError(tr("The game list is different from what was expected after removal."))
        except (OSError, ValueError) as error:
            try:
                for group, original in reversed(rewritten):
                    current = read_flash(reader, group, group + FLASH_ERASE_GROUP)
                    rewrite_flash_group(reader, group, current, original)
                if sram_attempted:
                    write_verified_sram(reader, sram_start, previous_sram, original_sram)
                if list_roms(reader) != entries or reader.read_sram() != original_sram:
                    raise ValueError(tr("The original menu or saves could not be verified."))
                recovery = tr("The original game list and saves were restored.")
            except (OSError, ValueError) as recovery_error:
                recovery = tr("Automatic recovery could not be verified. {0}", recovery_error)
            raise ValueError(tr("{0} {1} Backups at {2}.", error, recovery, backup_folder)) from error
        return result, backups


def import_rom(source, input_file, backup_folder, report, *, allow_erase=False):
    data = read_input_rom(input_file)
    with source.open() as reader:
        report(tr("Reading the cartridge menu"), 0)
        loader = reader.read_block(0)
        install_menu = loader == ERASED_BLOCK
        if install_menu:
            if any(reader.read_block(offset) != ERASED_BLOCK for offset in range(ROM_BLOCK, BOOT_MENU_SIZE, ROM_BLOCK)):
                raise InvalidTransfer(tr("Recover or reset the damaged GBA menu before uploading games."))
            loader = build_boot_menu(gba_boot_logo(data))[:ROM_BLOCK]
        if gba_title(loader) != "EFABoot":
            raise ValueError(tr("Importing games requires an EFABoot GBA menu on the cartridge."))
        records = list(menu_records(reader, loader))
        if not records:
            raise ValueError(tr("The cartridge has no valid menu."))
        if len(records) > MENU_MAX_GAMES:
            raise InvalidTransfer(tr("The cartridge has reached its game limit. Remove a game to continue."))
        last_offset, last_size, last_header = records[-1]
        tail = last_offset + last_size
        image, save_size = prepare_rom(data, loader)
        end = tail + len(image)
        used_sram = sum(header[0xba] * 4096 for _, _, header in records)
        if used_sram + save_size > SRAM_CAPACITY:
            raise InvalidTransfer(tr("The cartridge has no room for this game's save."))
        if end > ROM_CAPACITY:
            raise InvalidTransfer(tr("The game does not fit on the cartridge. Remove a game to free up space."))
        names = None
        if supports_menu_names(loader):
            names = boot_menu_names(loader, records)
            names.append(encoded_menu_name(image))

        blocks = {}
        pending = {}
        erase_groups = {}
        for address in range(tail, end, ROM_BLOCK):
            index = address - tail
            report(tr("Checking space for the ROM"), index * 15 // len(image))
            before = reader.read_block(address)
            blocks[address] = before
            if before == image[index:index + ROM_BLOCK]:
                continue
            if before != ERASED_BLOCK:
                if not allow_erase:
                    raise OccupiedFlash(tr("The space at 0x{0:08x} contains old data.", address))
                erase_groups[address // FLASH_ERASE_GROUP * FLASH_ERASE_GROUP] = None
            pending[address] = before

        sram = verified_sram(reader, report, start=15, end=20)
        backup = preserve_backup(backup_folder, "sram-before-rom-import.bin", sram)
        link = last_header[0xbe] == 0xcf
        if link:
            last_block = reader.read_block(last_offset)
            if not install_menu and last_block[:192] != last_header:
                raise ValueError(tr("The previous header changed. Refresh the menu and try again."))
            preserve_backup(backup_folder, f"flash-{last_offset:08x}-before-link.bin", last_block)
        for number, group in enumerate(erase_groups):
            report(tr("Backing up flash sectors"), 20 + number * 15 // len(erase_groups))
            addresses = range(group, group + FLASH_ERASE_GROUP, ROM_BLOCK)
            snapshot = b"".join(blocks[address] if address in blocks else reader.read_block(address)
                                for address in addresses)
            erase_groups[group] = snapshot
            preserve_backup(backup_folder, f"flash-{group:08x}-before-erase.bin", snapshot)

        try:
            for number, (group, snapshot) in enumerate(erase_groups.items()):
                report(tr("Erasing sectors and restoring neighboring blocks"),
                       35 + number * 25 // len(erase_groups))
                reuse_flash_group(reader, group, snapshot, tail, end)
                for address in range(max(tail, group), min(end, group + FLASH_ERASE_GROUP), ROM_BLOCK):
                    pending[address] = ERASED_BLOCK

            # Publish the header after writing both the game body and its menu name.
            addresses = sorted(address for address in pending if address != tail)
            for number, address in enumerate(addresses):
                report(tr("Writing and verifying the ROM"), 60 + number * 35 // len(addresses))
                index = address - tail
                expected = image[index:index + ROM_BLOCK]
                if expected != pending[address]:
                    # Preflight or the verified sector erase already read this blank block.
                    reader.program_block(address, pending[address], expected, blank_verified=True)
            if names is not None:
                updated = apply_menu_names(loader, names, len(names))
                before_menu = ERASED_BLOCK if install_menu else loader
                update_boot_menu(reader, before_menu, updated, backup_folder, report)
                if link and last_offset == 0:
                    last_block = updated
            if tail in pending:
                reader.program_block(tail, pending[tail], image[:ROM_BLOCK])
            if link:
                report(tr("Updating the last menu entry"), 98)
                linked = bytearray(last_block)
                linked[0xbe] = 0xce
                reader.program_block(last_offset, last_block, linked)
        except (OSError, ValueError) as error:
            raise ValueError(tr("{0} Backups at {1}.", error, backup_folder)) from error
        if reader.read_sram() != sram:
            raise ValueError(tr("SRAM differs after writing. Backup at {0}.", backup))
        entries = list_roms(reader)
        if not entries or entries[-1].offset != tail or entries[-1].size != len(image):
            raise ValueError(tr("The ROM was written, but its menu entry could not be verified."))
        return entries, backup
