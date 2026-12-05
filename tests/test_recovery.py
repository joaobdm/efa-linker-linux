from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from efa import ERASED_BLOCK, FLASH_ERASE_GROUP, ROM_BLOCK, SRAM_CAPACITY
from efa_library import InvalidTransfer, list_roms, read_flash
from efa_recovery import BOOT_SIZE, STOCK_BOOT_SIZE, empty_boot_menu, recover_menu, reset_cartridge
from test_transfers import MemoryCartridge, header, ignore_progress


TEST_CAPACITY = 2 * FLASH_ERASE_GROUP


class RecoveryCartridge(MemoryCartridge):
    def __init__(self):
        super().__init__()
        self.events = []
        self.flash.clear()

    def prepare_flash(self, bank):
        self.events.append(f"bank {bank}")

    def erase_span(self, address, size, snapshot):
        self.events.append(f"erase {address:x}")
        super().erase_span(address, size, snapshot)

    def program_block(self, address, before, image, **kwargs):
        self.events.append(f"program {address:x}")
        super().program_block(address, before, image, **kwargs)

    def write_sram(self, offset, data):
        self.events.append("write sram")
        super().write_sram(offset, data)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.backups = self.folder / "Backups"
        template = header(b"EFABoot", b"BOOT", 0, 0, 0)
        template[0x584:0x594] = bytes.fromhex("174a184980231b01101c1a1c03f01afd")
        template[0x5e8:0x5ec] = b"\x00\x78\x00\x08"
        stock = bytes(template).ljust(STOCK_BOOT_SIZE, b"\x42")
        self.archive = self.folder / "efasimple.zip"
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("EFABoot.bin", stock)
        constants = patch.multiple(
            "efa_recovery", STOCK_BOOT_SHA256=sha256(stock).hexdigest(),
            BOOT_CODE_SHA256=sha256(stock[0xc0:0x4d88]).hexdigest(),
            GBA_LOGO_SHA256=sha256(stock[4:0xa0]).hexdigest(),
            ROM_CAPACITY=TEST_CAPACITY, BANK_SIZE=FLASH_ERASE_GROUP,
        )
        constants.start()
        self.addCleanup(constants.stop)
        self.cart = RecoveryCartridge()
        self.game = header(b"OLD GAME", b"OLD1", 4, 2, 0xcf)
        loader = bytearray(empty_boot_menu(self.archive))
        loader[0xbe] = 0xce
        self.menu_file = self.folder / "efa-boot-backup.bin"
        self.menu_file.write_bytes(loader)
        for address in range(0, BOOT_SIZE, ROM_BLOCK):
            self.cart.flash[address] = bytes(loader[address:address + ROM_BLOCK])
        self.cart.flash[BOOT_SIZE] = self.game
        self.cart.flash[BOOT_SIZE + ROM_BLOCK] = b"\x5a" * ROM_BLOCK
        self.cart.flash[FLASH_ERASE_GROUP + ROM_BLOCK] = b"\x4c" * ROM_BLOCK

    def test_reset_backs_up_every_bank_and_sram_before_reinstalling(self):
        original = read_flash(self.cart, 0, TEST_CAPACITY)
        sram = self.cart.sram
        self.cart.flash[0] = ERASED_BLOCK
        original = ERASED_BLOCK + original[ROM_BLOCK:]

        backup = reset_cartridge(self.cart, self.archive, self.backups, ignore_progress)

        self.assertEqual((backup / "flash.bin").read_bytes(), original)
        self.assertEqual((backup / "efa-sram.bin").read_bytes(), sram)
        self.assertIn(sha256(original).hexdigest(), (backup / "SHA256SUMS").read_text())
        self.assertEqual(read_flash(self.cart, 0, BOOT_SIZE), empty_boot_menu(self.archive))
        self.assertEqual(read_flash(self.cart, BOOT_SIZE, TEST_CAPACITY), b"\xff" * (TEST_CAPACITY - BOOT_SIZE))
        self.assertEqual(self.cart.sram, b"\xff" * SRAM_CAPACITY)
        self.assertEqual(list_roms(self.cart), [])
        self.assertLess(self.cart.events.index("write sram"), self.cart.events.index("program 0"))

    def test_reset_does_not_change_the_cart_when_backup_cannot_be_flushed(self):
        with patch("efa_recovery.os.fsync", side_effect=OSError("Disk unavailable")):
            with self.assertRaisesRegex(OSError, "Disk unavailable"):
                reset_cartridge(self.cart, self.archive, self.backups, ignore_progress)
        self.assertEqual(self.cart.events, [])

    def test_reset_interruption_keeps_verified_backups(self):
        original = read_flash(self.cart, 0, TEST_CAPACITY)
        self.cart.fail_erase = True
        with self.assertRaisesRegex(ValueError, "The reset could not be verified"):
            reset_cartridge(self.cart, self.archive, self.backups, ignore_progress)
        (backup,) = self.backups.iterdir()
        self.assertEqual((backup / "flash.bin").read_bytes(), original)
        self.assertEqual((backup / "efa-sram.bin").read_bytes(), self.cart.sram)
        self.assertNotIn("program 0", self.cart.events)

    def test_recover_menu_reuses_current_games_and_never_writes_sram(self):
        self.cart.flash[0] = ERASED_BLOCK
        sram = self.cart.sram
        self.game[0xbe] = 0xce
        second_offset = BOOT_SIZE + 4 * ROM_BLOCK
        self.cart.flash[second_offset] = header(b"NEW GAME", b"NEW1", 2, 0, 0xcf)
        game_data = read_flash(self.cart, BOOT_SIZE, TEST_CAPACITY)

        entries, backup = recover_menu(self.cart, self.menu_file, self.backups, ignore_progress)

        self.assertEqual([item.code for item in entries], ["OLD1", "NEW1"])
        self.assertEqual(read_flash(self.cart, BOOT_SIZE, TEST_CAPACITY), game_data)
        self.assertEqual((backup / "flash.bin").read_bytes()[:ROM_BLOCK], ERASED_BLOCK)
        self.assertEqual(self.cart.sram, sram)
        self.assertNotIn("write sram", self.cart.events)
        self.assertIsNone(recover_menu(self.cart, self.menu_file, self.backups, ignore_progress)[1])

    def test_recovery_refuses_to_hide_an_invalid_game_header(self):
        self.game[0xbd] ^= 1
        with self.assertRaisesRegex(InvalidTransfer, "invalid headers"):
            recover_menu(self.cart, self.menu_file, self.backups, ignore_progress)
        self.assertEqual(self.cart.events, [])
