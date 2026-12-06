"""Smoke test the assets and native dependencies of a release executable."""

from hashlib import sha256
import subprocess
import sys

from PySide6.QtWidgets import QApplication

from efa import BUNDLED_FIRMWARE, firmware_chunks
from efa_library import BUNDLED_MENU, Demo, list_roms
from efa_usb import discover
from efa_usb_setup import WINUSB_HELPER


def check(window, result):
    try:
        firmware = BUNDLED_FIRMWARE.read_bytes()
        menu = BUNDLED_MENU.read_bytes()
        assert firmware_chunks(firmware)
        assert 192 < len(menu) < 0x7800
        assert window.language_picker.count() == 2
        for i in range(window.language_picker.count()):
            assert not window.language_picker.itemIcon(i).pixmap(20, 15).isNull()
        assert not QApplication.windowIcon().pixmap(32, 32).isNull()
        window.apply_language("pt-BR")
        window.retranslate()
        assert window.tabs.tabText(1) == "Avançado"
        assert not window.qt_translator.isEmpty()
        demo = Demo()
        with demo.open() as reader:
            entries = list_roms(reader)
        window.show_source(demo, entries)
        assert window.game_list.count() == 3
        # Opening a libusb context exercises the shipped shared library without writing to USB.
        discover()
        if sys.platform == "win32":
            subprocess.run([WINUSB_HELPER, "--self-test"], check=True, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        QApplication.processEvents()
    except Exception as error:
        result.write_text(f"{type(error).__name__}: {error}\n", encoding="utf-8")
        return 1
    result.write_text(
        f"OK\n{sha256(firmware).hexdigest()} fx1.ihx\n{sha256(menu).hexdigest()} menu.rom\n",
        encoding="ascii",
    )
    return 0
