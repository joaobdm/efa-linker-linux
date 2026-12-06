from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from efa import (
    BANK_SIZE, ERASED_BLOCK, FLASH_ERASE_GROUP, FLASH_PARAMETER_BLOCK, ROM_BLOCK, SRAM_CAPACITY, SimpleCart,
)
from efa_library import (
    MENU_NAMES_OFFSET, MENU_NAME_SIZE, InvalidTransfer, OccupiedFlash, bundled_menu_matches, dump_save,
    file_name, import_rom, list_roms, prepare_rom, remove_rom, remove_save, rename_rom, repair_menu_names,
    restore_save,
)


def header(title, code, blocks, save_blocks, flag):
    block = bytearray(ERASED_BLOCK)
    block[0xa0:0xac] = title.ljust(12, b"\x00")
    block[0xac:0xb0] = code
    block[0xb2] = 0x96
    block[0xb8:0xba] = blocks.to_bytes(2, "little")
    block[0xba:0xbd] = bytes((save_blocks, 0, bool(save_blocks)))
    block[0xbd] = (-sum(block[0xa0:0xbd]) - 0x19) & 0xff
    block[0xbe] = flag
    return block


def ignore_progress(message, percent):
    pass


class MemoryCartridge:
    def __init__(self):
        self.loader = header(b"EFABoot", b"BOOT", 5, 0, 0xce)
        self.game = header(b"OLD GAME", b"OLD1", 4, 2, 0xcf)
        self.flash = {0: self.loader, 5 * ROM_BLOCK: self.game}
        self.sram = bytes(range(256)) * (SRAM_CAPACITY // 256)
        self.fail_erase = False
        self.corrupt_next_save = False

    def open(self):
        return nullcontext(self)

    def read_block(self, address):
        return bytes(self.flash.get(address, ERASED_BLOCK))

    def program_block(self, address, before, image, *, blank_verified=False):
        if blank_verified:
            assert before == ERASED_BLOCK
        assert self.read_block(address) == before
        assert all(old & new == new for old, new in zip(before, image))
        self.flash[address] = bytes(image)

    def erase_flash_group(self, address, snapshot):
        self.erase_span(address, FLASH_ERASE_GROUP, snapshot)

    def erase_boot_sector(self, snapshot):
        self.erase_span(0, FLASH_PARAMETER_BLOCK, snapshot)

    def erase_span(self, address, size, snapshot):
        offsets = range(address, address + size, ROM_BLOCK)
        assert snapshot == b"".join(self.read_block(offset) for offset in offsets)
        for offset in offsets:
            self.flash.pop(offset, None)
        if self.fail_erase:
            raise OSError("USB reported a flash erase error")

    def read_sram(self):
        return self.sram

    def write_sram(self, offset, data):
        if self.corrupt_next_save:
            self.corrupt_next_save = False
            data = bytes([data[0] ^ 1]) + data[1:]
        self.sram = self.sram[:offset] + data + self.sram[offset + len(data):]


class TransferTests(unittest.TestCase):
    def test_first_upload_installs_the_included_menu_on_blank_flash(self):
        cart = MemoryCartridge()
        cart.flash.clear()
        game = header(b"FIRST GAME", b"NEW1", 1, 0, 0xcf)
        logo = sha256(game[4:0xa0]).hexdigest()
        with TemporaryDirectory() as temporary, patch("efa_library.GBA_LOGO_SHA256", logo):
            folder = Path(temporary)
            path = folder / "first.gba"
            path.write_bytes(game)
            entries, _ = import_rom(cart, path, folder / "backups", ignore_progress)

        self.assertTrue(bundled_menu_matches(cart.read_block(0)))
        self.assertEqual([(entry.code, entry.offset) for entry in entries], [("NEW1", 5 * ROM_BLOCK)])

    def test_erase_group_checks_if_first_command_also_cleared_the_next_address(self):
        cart = SimpleCart(transport=Mock())
        cart.prepare_flash = Mock()
        group = FLASH_ERASE_GROUP
        data = b"\x00" * ROM_BLOCK
        flash = dict.fromkeys(range(group, group + FLASH_ERASE_GROUP, ROM_BLOCK), data)
        cart.read_block = Mock(side_effect=lambda offset: flash.get(offset, ERASED_BLOCK))
        cart.erase_flash_at_word = Mock(side_effect=lambda word: flash.clear())

        cart.erase_flash_group(group, data * (FLASH_ERASE_GROUP // ROM_BLOCK))

        cart.erase_flash_at_word.assert_called_once_with(group // 2)
        self.assertEqual(cart.read_block.call_count, 20)

    def test_verified_blank_programming_selects_bank_and_checks_readback(self):
        cart = SimpleCart(transport=Mock())
        cart.select_bank = Mock()
        cart.prepare_flash = Mock()
        cart.unlocked_flash = Mock(return_value=nullcontext())
        cart.flash_command = Mock()
        image = b"\x00" * ROM_BLOCK
        cart.read_block = Mock(return_value=image)
        with patch("efa.time.sleep"):
            cart.program_block(BANK_SIZE, ERASED_BLOCK, image, blank_verified=True)
        cart.select_bank.assert_called_once_with(1)
        cart.read_block.assert_called_once_with(BANK_SIZE)

        cart.read_block.return_value = ERASED_BLOCK
        with patch("efa.time.sleep"), self.assertRaisesRegex(ValueError, "readback mismatch"):
            cart.program_block(BANK_SIZE, ERASED_BLOCK, image, blank_verified=True)

    def test_repair_menu_names_preserves_official_name_flash_and_sram(self):
        cart = MemoryCartridge()
        cart.loader[0x584:0x594] = bytes.fromhex("174a184980231b01101c1a1c03f01afd")
        cart.loader[0x5e8:0x5ec] = b"\x00\x78\x00\x08"
        cart.loader[MENU_NAMES_OFFSET:MENU_NAMES_OFFSET + 3 * MENU_NAME_SIZE] = b"\x00" * (3 * MENU_NAME_SIZE)
        cart.loader[MENU_NAMES_OFFSET:MENU_NAMES_OFFSET + 6] = b"CUSTOM"
        cart.game[0xbe] = 0xce
        cart.flash[9 * ROM_BLOCK] = header(b"SECOND GAME", b"SEC2", 1, 0, 0xcf)
        original_game = cart.read_block(5 * ROM_BLOCK)
        original_sram = cart.sram
        original_loader = cart.read_block(0)
        with TemporaryDirectory() as folder:
            backup = repair_menu_names(cart, Path(folder), ignore_progress)
            self.assertIsNone(repair_menu_names(cart, Path(folder), ignore_progress))
            self.assertEqual(backup.read_bytes()[:ROM_BLOCK], original_loader)
        new_loader = cart.read_block(0)
        second = MENU_NAMES_OFFSET + MENU_NAME_SIZE
        self.assertEqual(new_loader[:second], original_loader[:second])
        self.assertEqual(new_loader[second:second + MENU_NAME_SIZE], b"SECOND GAME".ljust(MENU_NAME_SIZE, b"\x00"))
        self.assertEqual(new_loader[second + MENU_NAME_SIZE:], original_loader[second + MENU_NAME_SIZE:])
        self.assertEqual(cart.read_block(5 * ROM_BLOCK), original_game)
        self.assertEqual(cart.sram, original_sram)

    def test_import_and_remove_keep_console_names_in_menu_order(self):
        cart = MemoryCartridge()
        cart.loader[0x584:0x594] = bytes.fromhex("174a184980231b01101c1a1c03f01afd")
        cart.loader[0x5e8:0x5ec] = b"\x00\x78\x00\x08"
        cart.loader[MENU_NAMES_OFFSET:MENU_NAMES_OFFSET + 2 * MENU_NAME_SIZE] = b"CUSTOM\x00".ljust(
            2 * MENU_NAME_SIZE, b"\x00"
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "new.gba"
            path.write_bytes(header(b"NEW GAME", b"NEW1", 1, 0, 0xcf))
            backups = Path(folder) / "backups"
            entries, _ = import_rom(cart, path, backups, ignore_progress)
            start = MENU_NAMES_OFFSET
            end = start + 2 * MENU_NAME_SIZE
            self.assertEqual(cart.read_block(0)[start:end],
                             b"CUSTOM".ljust(MENU_NAME_SIZE, b"\x00")
                             + b"NEW GAME".ljust(MENU_NAME_SIZE, b"\x00"))
            entries, _ = remove_rom(cart, entries[0], backups, ignore_progress)
            self.assertEqual([entry.code for entry in entries], ["NEW1"])
            self.assertEqual(cart.read_block(0)[start:end], b"NEW GAME".ljust(2 * MENU_NAME_SIZE, b"\x00"))

    def test_rename_updates_only_the_selected_menu_name_and_keeps_its_save(self):
        cart = MemoryCartridge()
        cart.loader[0x584:0x594] = bytes.fromhex("174a184980231b01101c1a1c03f01afd")
        cart.loader[0x5e8:0x5ec] = b"\x00\x78\x00\x08"
        cart.game[0xbe] = 0xce
        game_offset = 9 * ROM_BLOCK
        cart.flash[game_offset] = header(b"SECOND GAME", b"SEC2", 1, 1, 0xcf)
        original_sram = cart.sram[:8192] + b"\x07" * 4096 + cart.sram[12288:]
        cart.sram = original_sram
        original_menu = cart.read_block(0)
        original_game = cart.read_block(game_offset)
        first, selected = list_roms(cart)

        with TemporaryDirectory() as folder:
            directory = Path(folder)
            for invalid_name in ("   ", "X" * 32, "Game?"):
                with self.subTest(name=invalid_name), self.assertRaises(InvalidTransfer):
                    rename_rom(cart, selected, invalid_name, directory, ignore_progress)
            self.assertEqual(cart.read_block(0), original_menu)
            self.assertEqual(list(directory.iterdir()), [])

            entries, backup = rename_rom(cart, selected, "  Missão Zero  ", directory, ignore_progress)
            renamed = entries[1]
            self.assertEqual(renamed, selected)
            self.assertEqual(renamed.display_title, "MISSAO ZERO")
            self.assertEqual(list_roms(cart)[1].display_title, renamed.display_title)
            self.assertEqual(backup.read_bytes()[:ROM_BLOCK], original_menu)
            start = MENU_NAMES_OFFSET + MENU_NAME_SIZE
            end = start + MENU_NAME_SIZE
            expected = original_menu[:start] + b"MISSAO ZERO".ljust(MENU_NAME_SIZE, b"\x00") + original_menu[end:]
            self.assertEqual(cart.read_block(0), expected)
            self.assertEqual(cart.read_block(game_offset), original_game)
            self.assertEqual(cart.sram, original_sram)

            save = directory / file_name(renamed, "sav")
            self.assertEqual(save.name, "MISSAO ZERO.sav")
            dump_save(cart, renamed, save, ignore_progress)
            self.assertEqual(save.read_bytes(), b"\x07" * 4096)
            self.assertIsNone(rename_rom(cart, renamed, "Missão Zero", directory, ignore_progress)[1])

            (remaining,), _ = remove_rom(cart, first, directory, ignore_progress)
            self.assertEqual(remaining.display_title, "MISSAO ZERO")
            self.assertEqual(remaining.save_offset, 0)
            self.assertEqual(cart.sram[:4096], save.read_bytes())

    def test_remove_middle_game_relocates_later_rom_and_save(self):
        cart = MemoryCartridge()
        cart.game[0xbe] = 0xce
        middle = 9 * ROM_BLOCK
        tail = 10 * ROM_BLOCK
        cart.flash[middle] = header(b"MIDDLE", b"MID1", 1, 1, 0xce)
        cart.flash[tail] = header(b"LAST GAME", b"TAIL", 2, 2, 0xcf)
        cart.flash[tail + ROM_BLOCK] = b"\x24" * ROM_BLOCK
        right = cart.read_block(tail)
        original_sram = b"\x11" * 8192 + b"\x22" * 4096 + b"\x33" * 8192 + b"\x44" * (SRAM_CAPACITY - 20480)
        cart.sram = original_sram
        entries = list_roms(cart)
        with TemporaryDirectory() as folder:
            after, backups = remove_rom(cart, entries[1], Path(folder), ignore_progress)
            self.assertEqual([item.code for item in after], ["OLD1", "TAIL"])
            self.assertEqual(after[1].offset, middle)
            self.assertEqual(after[1].save_offset, 8192)
            self.assertEqual(cart.read_block(middle), right)
            self.assertEqual(cart.read_block(tail), b"\x24" * ROM_BLOCK)
            self.assertEqual(cart.sram, original_sram[:8192] + original_sram[12288:20480]
                             + b"\xff" * 4096 + original_sram[20480:])
            self.assertEqual(backups[1].read_bytes(), original_sram)

    def test_remove_only_game_then_reuse_the_space(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        with TemporaryDirectory() as folder:
            backups = Path(folder) / "backups"
            entries, files = remove_rom(cart, entry, backups, ignore_progress)
            self.assertEqual(entries, [])
            self.assertEqual(cart.read_block(0)[0xbe], 0xcf)
            self.assertEqual(len(files), 3)
            path = Path(folder) / "new.gba"
            path.write_bytes(header(b"NEW GAME", b"NEW1", 1, 0, 0xcf))
            imported, _ = import_rom(cart, path, backups, ignore_progress, allow_erase=True)
            self.assertEqual([item.code for item in imported], ["NEW1"])
            self.assertEqual(imported[0].offset, entry.offset)

    def test_remove_game_recovers_menu_when_sector_erase_fails(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        cart.fail_erase = True
        original = cart.sram
        with TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "were restored"):
                remove_rom(cart, entry, Path(folder), ignore_progress)
        self.assertEqual(list_roms(cart), [entry])
        self.assertEqual(cart.sram, original)

    def test_remove_game_recovers_flash_when_the_save_update_fails(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        cart.corrupt_next_save = True
        original = cart.sram
        with TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "were restored"):
                remove_rom(cart, entry, Path(folder), ignore_progress)
        self.assertEqual(list_roms(cart), [entry])
        self.assertEqual(cart.sram, original)

    def test_remove_save_leaves_game_and_other_saves_unchanged(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        original = cart.sram
        with TemporaryDirectory() as folder:
            backup = remove_save(cart, entry, Path(folder), ignore_progress)
            self.assertEqual(backup.read_bytes(), original)
            self.assertIsNone(remove_save(cart, entry, Path(folder), ignore_progress))
        self.assertEqual(list_roms(cart), [entry])
        self.assertEqual(cart.sram, b"\xff" * entry.save_size + original[entry.save_size:])

    def test_reusing_flash_preserves_neighbor_blocks(self):
        cart = MemoryCartridge()
        cart.flash[8 * ROM_BLOCK] = b"\x88" * ROM_BLOCK
        cart.flash[9 * ROM_BLOCK] = b"\x11" * ROM_BLOCK
        cart.flash[11 * ROM_BLOCK] = b"\x22" * ROM_BLOCK
        sram = cart.sram
        incoming = header(b"NEW GAME", b"NEW1", 2, 0, 0xcf) + b"\xa5" * ROM_BLOCK
        incoming[0x200:0x209] = b"SRAM_V110"
        prepared, _ = prepare_rom(incoming, cart.loader)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "new.gba"
            path.write_bytes(incoming)
            backups = Path(folder) / "backups"
            before = dict(cart.flash)
            with self.assertRaises(OccupiedFlash):
                import_rom(cart, path, backups, ignore_progress)
            self.assertEqual(cart.flash, before)
            self.assertFalse(backups.exists())

            erase = cart.erase_flash_group

            def erase_after_single_scan(address, snapshot):
                for block in (9 * ROM_BLOCK, 10 * ROM_BLOCK):
                    self.assertEqual(read.call_args_list.count(call(block)), 1)
                erase(address, snapshot)

            with (patch.object(cart, "read_block", wraps=cart.read_block) as read,
                  patch.object(cart, "erase_flash_group", side_effect=erase_after_single_scan)):
                entries, backup = import_rom(cart, path, backups, ignore_progress, allow_erase=True)
            self.assertEqual([entry.code for entry in entries], ["OLD1", "NEW1"])
            self.assertEqual(entries[-1].save_offset, 8192)
            self.assertEqual(entries[-1].save_size, 32768)
            self.assertEqual(cart.read_block(8 * ROM_BLOCK), before[8 * ROM_BLOCK])
            self.assertEqual(cart.read_block(11 * ROM_BLOCK), before[11 * ROM_BLOCK])
            self.assertEqual(cart.read_block(9 * ROM_BLOCK) + cart.read_block(10 * ROM_BLOCK), prepared)
            self.assertEqual(cart.read_block(5 * ROM_BLOCK)[0xbe], 0xce)
            self.assertEqual(cart.sram, sram)
            self.assertEqual(backup.read_bytes(), sram)
            (flash_backup,) = backups.glob("*-before-erase.bin")
            self.assertEqual(len(flash_backup.read_bytes()), FLASH_ERASE_GROUP)
            self.assertEqual(flash_backup.read_bytes()[ROM_BLOCK:2 * ROM_BLOCK], before[9 * ROM_BLOCK])

    def test_failed_erase_recovers_old_rom_blocks(self):
        cart = MemoryCartridge()
        cart.fail_erase = True
        old_body = b"\x88" * ROM_BLOCK
        cart.flash[8 * ROM_BLOCK] = old_body
        cart.flash[9 * ROM_BLOCK] = b"\x11" * ROM_BLOCK
        with TemporaryDirectory() as folder:
            path = Path(folder) / "new.gba"
            path.write_bytes(header(b"NEW GAME", b"NEW1", 1, 0, 0xcf))
            with self.assertRaisesRegex(ValueError, "Backups at"):
                import_rom(cart, path, Path(folder) / "backups", ignore_progress, allow_erase=True)
        self.assertEqual(cart.read_block(8 * ROM_BLOCK), old_body)
        self.assertEqual([entry.code for entry in list_roms(cart)], ["OLD1"])

    def test_save_import_verifies_and_restores_original_on_corruption(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        original = cart.sram
        incoming = b"\xa5" * entry.save_size
        with TemporaryDirectory() as folder, patch("efa_library.datetime") as clock:
            clock.now.return_value.strftime.return_value = "20261205-120000-000000"
            path = Path(folder) / "new.sav"
            path.write_bytes(incoming)
            backups = Path(folder) / "backups"
            cart.corrupt_next_save = True
            with self.assertRaisesRegex(ValueError, "The original SRAM was verified"):
                restore_save(cart, entry, path, backups, ignore_progress)
            self.assertEqual(cart.sram, original)
            backup = restore_save(cart, entry, path, backups, ignore_progress)
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(len(list(backups.iterdir())), 2)
            self.assertEqual(cart.sram, incoming + original[entry.save_size:])

    def test_small_eeprom_save_keeps_the_rest_of_its_allocation(self):
        cart = MemoryCartridge()
        (entry,) = list_roms(cart)
        original = cart.sram
        with TemporaryDirectory() as folder:
            path = Path(folder) / "eeprom.sav"
            path.write_bytes(b"\xa5" * 512)
            backups = Path(folder) / "backups"
            with self.assertRaises(ValueError):
                restore_save(cart, entry, path, backups, ignore_progress)
            self.assertFalse(backups.exists())

            cart.game[0xbc] = 2
            cart.game[0xbd] = (-sum(cart.game[0xa0:0xbd]) - 0x19) & 0xff
            restore_save(cart, entry, path, backups, ignore_progress)
        self.assertEqual(cart.sram, b"\xa5" * 512 + original[512:])


if __name__ == "__main__":
    unittest.main()
