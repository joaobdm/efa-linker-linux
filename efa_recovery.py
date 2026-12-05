"""Back up and recover an EFA Simple without relying on its current menu."""

import ctypes
from datetime import datetime
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from efa import (
    BANK_SIZE, ERASED_BLOCK, FLASH_ERASE_GROUP, ROM_BLOCK, ROM_CAPACITY, SRAM_CAPACITY,
    gba_title, menu_records,
)
from efa_i18n import tr
from efa_library import (
    BOOT_MENU_SIZE, GBA_LOGO_SHA256, InvalidTransfer, MENU_NAMES_OFFSET, MENU_NAME_SIZE,
    apply_menu_names, boot_menu_names, build_boot_menu, bundled_menu_matches, encoded_menu_name,
    gba_boot_logo,
    list_roms, read_flash, rewrite_flash_group, supports_menu_names, verified_sram, write_verified_sram,
)

BOOT_SIZE = BOOT_MENU_SIZE
STOCK_BOOT_SIZE = 129548
STOCK_BOOT_SHA256 = "23b9d77705bb01f6c30057fb978a922a41ef769864b0f948cae0293a2e53c258"
BOOT_CODE_SHA256 = "5ceaacc6d284d6704bee8eeb13082c2cc34bd9c3dd430fe8a5b8bed58b756070"


def sync_directory(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish_backup(staging, target):
    sync_directory(staging)
    if os.name == "nt":
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
        move.restype = ctypes.c_int
        if not move(str(staging), str(target), 8):  # MOVEFILE_WRITE_THROUGH
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        staging.rename(target)
        sync_directory(target.parent)


def write_checked_backup(path, chunks):
    expected = hashlib.sha256()
    with path.open("xb") as file:
        for chunk in chunks:
            file.write(chunk)
            expected.update(chunk)
        file.flush()
        os.fsync(file.fileno())
    actual = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024**2), b""):
            actual.update(chunk)
    if actual.digest() != expected.digest():
        raise OSError(tr("Backup readback mismatch for {0}.", path.name))
    return expected.hexdigest()


def save_recovery_backup(folder, action, flash_blocks, sram):
    # Flush newly created parent entries as well as both files and the final directory.
    missing = []
    parent = folder
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    folder.mkdir(parents=True, exist_ok=True)
    for directory in reversed(missing):
        sync_directory(directory.parent)

    with TemporaryDirectory(prefix=".efa-recovery-", dir=folder) as pending:
        staging = Path(pending)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = folder / f"{stamp}-{action}-{staging.name.rsplit('-', 1)[-1]}"
        flash_hash = write_checked_backup(staging / "flash.bin", flash_blocks)
        sram_hash = write_checked_backup(staging / "efa-sram.bin", (sram,))
        checksums = f"{flash_hash}  flash.bin\n{sram_hash}  efa-sram.bin\n"
        write_checked_backup(staging / "SHA256SUMS", (checksums.encode("ascii"),))
        publish_backup(staging, target)
    return target


def empty_boot_menu(source):
    try:
        with source.open("rb") as file:
            if file.read(4) == b"PK\x03\x04":
                with ZipFile(file) as archive:
                    entry = archive.getinfo("EFABoot.bin")
                    if entry.file_size != STOCK_BOOT_SIZE:
                        raise ValueError(tr("Unexpected EFABoot.bin file size."))
                    stock = archive.read(entry)
            else:
                file.seek(0)
                stock = file.read(STOCK_BOOT_SIZE + 1)
                if len(stock) != STOCK_BOOT_SIZE:
                    raise ValueError(tr("Unexpected EFABoot.bin file size."))
        if hashlib.sha256(stock).hexdigest() != STOCK_BOOT_SHA256:
            raise ValueError(tr("Unexpected EFABoot.bin version."))
    except (BadZipFile, KeyError, RuntimeError, ValueError) as error:
        raise InvalidTransfer(tr("Select the original EFA Simple 1.0 EFABoot.bin or ZIP.")) from error

    loader = bytearray(stock.ljust(BOOT_SIZE, b"\xff"))
    loader[0xb5] |= 0xc0
    loader[0xb8:0xba] = (BOOT_SIZE // ROM_BLOCK).to_bytes(2, "little")
    loader[0xbd] = (-sum(loader[0xa0:0xbd]) - 0x19) & 0xff
    loader[0xbe] = 0xcf  # The bootloader is the last entry of the empty menu.
    loader[MENU_NAMES_OFFSET:MENU_NAMES_OFFSET + 32 * MENU_NAME_SIZE] = bytes(32 * MENU_NAME_SIZE)
    return bytes(loader)


def valid_gba_header(header, logo):
    return (header[4:0xa0] == logo and header[0xb2] == 0x96
            and header[0xbd] == (-sum(header[0xa0:0xbd]) - 0x19) & 0xff)


def load_menu_backup(path):
    with path.open("rb") as file:
        loader = file.read(BOOT_SIZE)
    if (len(loader) != BOOT_SIZE or not supports_menu_names(loader)
            or (not bundled_menu_matches(loader)
                and hashlib.sha256(loader[0xc0:0x4d88]).hexdigest() != BOOT_CODE_SHA256)
            or hashlib.sha256(loader[4:0xa0]).hexdigest() != GBA_LOGO_SHA256
            or not valid_gba_header(loader[:192], loader[4:0xa0])
            or int.from_bytes(loader[0xb8:0xba], "little") * ROM_BLOCK != BOOT_SIZE
            or loader[0xba] != 0 or loader[0xbe] not in (0xce, 0xcf)):
        raise InvalidTransfer(tr("Select a flash or GBA menu backup from this cartridge."))
    return loader


def menu_for_current_games(reader, loader, *, current_menu=None):
    # Use the saved executable with the current chain, since a backup can predate transfers.
    first_game = reader.read_block(BOOT_SIZE)
    expected_flag = (current_menu or loader)[0xbe]
    if first_game == ERASED_BLOCK and expected_flag != 0xcf:
        raise InvalidTransfer(tr("The first game in the menu is missing. The menu was left untouched."))
    first_block = bytearray(loader[:ROM_BLOCK])
    if current_menu is not None:
        first_block[0xbe] = expected_flag
    else:
        first_block[0xbe] = 0xcf if first_game == ERASED_BLOCK else 0xce
    try:
        records = list(menu_records(reader, first_block))
    except ValueError as error:
        raise InvalidTransfer(tr("The game list on the cartridge is also damaged. The menu was left untouched.")) from error
    if (records[-1][2][0xbe] != 0xcf
            or any(not valid_gba_header(header, first_block[4:0xa0]) for _, _, header in records[1:])
            or sum(header[0xba] * 4096 for _, _, header in records) > SRAM_CAPACITY):
        raise InvalidTransfer(tr("The game list contains invalid headers. The menu was left untouched."))

    if current_menu is not None and supports_menu_names(current_menu):
        names = boot_menu_names(current_menu, records)
    else:
        names = [encoded_menu_name(header) for _, _, header in records[1:]]
    updated = apply_menu_names(first_block, names, len(names)) + loader[ROM_BLOCK:]
    return updated, records


def recover_menu(source, menu_backup, backup_folder, report):
    loader = load_menu_backup(menu_backup) if menu_backup else None
    with source.open() as reader:
        report(tr("Checking the menu and installed games"), 0)
        before = read_flash(reader, 0, FLASH_ERASE_GROUP)
        current_menu = None
        if loader is None:
            current = before[:ROM_BLOCK]
            logo = gba_boot_logo(current)
            if logo is not None and valid_gba_header(current[:192], logo):
                if (gba_title(current) not in ("EFABoot", "EFANdsBoot")
                        or int.from_bytes(current[0xb8:0xba], "little") * ROM_BLOCK != BOOT_SIZE
                        or current[0xba] != 0):
                    raise InvalidTransfer(tr("This cartridge has a different game layout. The menu was left untouched."))
                if current[0xbe] in (0xce, 0xcf):
                    current_menu = current
            logo = logo or gba_boot_logo(before[BOOT_SIZE:BOOT_SIZE + ROM_BLOCK])
            loader = build_boot_menu(logo)
        updated, records = menu_for_current_games(reader, loader, current_menu=current_menu)
        desired = updated + before[BOOT_SIZE:]
        if before == desired:
            return list_roms(reader), None

        sram = verified_sram(reader, report, start=15, end=35)
        report(tr("Saving the current menu and SRAM to disk"), 40)
        backup = save_recovery_backup(backup_folder, "before-menu-recovery", (before,), sram)
        try:
            report(tr("Rewriting the GBA menu"), 60)
            rewrite_flash_group(reader, 0, before, desired)
            report(tr("Verifying the menu, neighboring blocks, and SRAM"), 90)
            actual = read_flash(reader, 0, FLASH_ERASE_GROUP)
            if actual != desired or list(menu_records(reader, actual[:ROM_BLOCK])) != records:
                raise ValueError(tr("Menu readback mismatch after recovery."))
            if reader.read_sram() != sram:
                raise ValueError(tr("SRAM differs after menu recovery."))
            return list_roms(reader), backup
        except (OSError, ValueError) as error:
            try:
                current = read_flash(reader, 0, FLASH_ERASE_GROUP)
                rewrite_flash_group(reader, 0, current, before)
                if read_flash(reader, 0, FLASH_ERASE_GROUP) != before:
                    raise ValueError(tr("Previous flash contents could not be verified."))
            except (OSError, ValueError) as recovery:
                raise ValueError(tr("{0} Restoration could not be verified. Backup at {1}. {2}", error, backup, recovery)) from error
            raise ValueError(tr("{0} The previous flash contents were restored. Backup at {1}.", error, backup)) from error


def reset_cartridge(source, boot_menu, backup_folder, report):
    loader = empty_boot_menu(boot_menu) if boot_menu else None
    blank_group = ERASED_BLOCK * (FLASH_ERASE_GROUP // ROM_BLOCK)
    with source.open() as reader:
        sram = verified_sram(reader, report, end=5)

        def flash_blocks():
            for group in range(0, ROM_CAPACITY, FLASH_ERASE_GROUP):
                report(tr("Saving a full flash backup to disk"), 5 + group * 45 // ROM_CAPACITY)
                yield read_flash(reader, group, group + FLASH_ERASE_GROUP)

        backup = save_recovery_backup(backup_folder, "before-reset", flash_blocks(), sram)
        report(tr("Backup verified at {0}", backup), 50)
        if loader is None:
            with (backup / "flash.bin").open("rb") as image:
                logo = next((logo for block in iter(lambda: image.read(ROM_BLOCK), b"")
                             if (logo := gba_boot_logo(block))), None)
            loader = build_boot_menu(logo)
        desired_boot = loader + blank_group[BOOT_SIZE:]
        try:
            with (backup / "flash.bin").open("rb") as image:
                original_boot = image.read(FLASH_ERASE_GROUP)
                for address in range(0, ROM_CAPACITY, BANK_SIZE):
                    reader.prepare_flash(address // BANK_SIZE)
                for group in range(FLASH_ERASE_GROUP, ROM_CAPACITY, FLASH_ERASE_GROUP):
                    report(tr("Erasing and verifying flash"), 50 + group * 40 // ROM_CAPACITY)
                    before = image.read(FLASH_ERASE_GROUP)
                    if before != blank_group:
                        reader.erase_flash_group(group, before)
            report(tr("Erasing and verifying saves"), 91)
            blank_sram = b"\xff" * SRAM_CAPACITY
            if sram != blank_sram:
                write_verified_sram(reader, 0, blank_sram, sram)
            elif reader.read_sram() != blank_sram:
                raise ValueError(tr("SRAM changed after the backup."))
            report(tr("Installing and verifying the empty menu"), 96)
            rewrite_flash_group(reader, 0, original_boot, desired_boot)
            if read_flash(reader, 0, FLASH_ERASE_GROUP) != desired_boot or list_roms(reader):
                raise ValueError(tr("Empty menu readback mismatch."))
            if reader.read_sram() != blank_sram:
                raise ValueError(tr("SRAM did not match during the final check."))
        except (OSError, ValueError) as error:
            raise ValueError(tr("{0} The reset could not be verified. Backup at {1}.", error, backup)) from error
        return backup
