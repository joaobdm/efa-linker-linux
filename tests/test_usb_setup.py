from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from efa_usb import FirmwareEnumerationError, UsbAccessError, UsbError
import efa_usb_setup as setup


class UsbSetupTests(unittest.TestCase):
    def test_polkit_receives_the_same_scoped_rules_as_the_release(self):
        with patch.object(setup.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(setup.install_linux())
        command, = run.call_args.args
        rules = Path(setup.__file__).with_name("70-efa-linker.rules").read_text()
        self.assertEqual(run.call_args.kwargs["input"], rules)
        self.assertEqual(command[0], str(setup.PKEXEC))
        self.assertEqual(command[-1].count("udevadm trigger"), 3)
        self.assertIn("mv -fT", command[-1])

    def test_canceling_or_rejecting_linux_authorization(self):
        with patch.object(setup.subprocess, "run", return_value=SimpleNamespace(returncode=126)):
            self.assertFalse(setup.install_linux())
        with patch.object(setup.subprocess, "run", return_value=SimpleNamespace(returncode=127, stderr="Denied")):
            with self.assertRaisesRegex(OSError, "Denied"):
                setup.install_linux()

    def test_connection_errors_only_offer_the_relevant_setup(self):
        with patch.object(setup, "available", return_value=True), patch.object(setup.sys, "platform", "linux"):
            self.assertTrue(setup.can_install(UsbAccessError(-3, "open", "")))
            self.assertFalse(setup.can_install(UsbAccessError(-12, "open", "")))
            self.assertFalse(setup.can_install(UsbError(-3, "write", "")))
        with (
            patch.object(setup, "available", return_value=True),
            patch.object(setup.sys, "platform", "win32"),
            patch.object(setup, "windows_cartridge_present", return_value=True) as present,
        ):
            self.assertTrue(setup.can_install(UsbAccessError(-12, "open", "")))
            self.assertTrue(setup.can_install(FirmwareEnumerationError()))
            present.assert_called_once_with(initialized_only=True)
            self.assertFalse(setup.can_install(UsbAccessError(-4, "open", "")))

    def test_windows_fallback_detects_a_cartridge_without_a_libusb_handle(self):
        devices = ("USB\\VID_046D&PID_C077\\a\0USB\\VID_04B4&PID_6473\\b\0\0")

        def get_size(size, *_):
            setup.ctypes.cast(size, setup.ctypes.POINTER(wintypes.ULONG))[0] = len(devices)
            return 0

        def get_devices(filter_name, buffer, *_):
            self.assertEqual(filter_name, "USB")
            buffer[:] = devices
            return 0

        pnp = SimpleNamespace(CM_Get_Device_ID_List_SizeW=Mock(side_effect=get_size),
                              CM_Get_Device_ID_ListW=Mock(side_effect=get_devices))
        with patch.object(setup.sys, "platform", "win32"), patch.object(setup.ctypes, "WinDLL", return_value=pnp,
                                                                           create=True):
            self.assertTrue(setup.windows_cartridge_present())
            self.assertFalse(setup.windows_cartridge_present(initialized_only=True))
