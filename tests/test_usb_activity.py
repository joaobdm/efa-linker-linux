import unittest
from unittest.mock import Mock, call

from efa import BUNDLED_FIRMWARE, BUNDLED_ID, SimpleCart, firmware_chunks


class UsbActivityTests(unittest.TestCase):
    def test_included_firmware_contains_the_supported_usb_revision(self):
        chunks = firmware_chunks(BUNDLED_FIRMWARE.read_bytes())
        image = bytearray(max(start + len(data) for start, data in chunks))
        for start, data in chunks:
            image[start:start + len(data)] = data
        identity = b"".join(value.to_bytes(2, "little") for value in BUNDLED_ID)
        self.assertIn(b"\x12\x01\x00\x02\x00\x00\x00\x40" + identity, image)

    def test_included_firmware_waits_for_sram_write_status(self):
        transport = Mock()
        cart = SimpleCart(transport=transport, bundled=True)
        transport.bulk.return_value = b"\x00"
        save = bytes(range(64)) * 2
        cart.write_sram(0x8000, save)
        self.assertEqual(transport.bulk.call_args_list[-3:], [
            call(0x01, b"\x04\x00\x80\x00\x00\x02\x00"),
            call(0x01, save),
            call(0x81, b"\x00"),
        ])
        transport.bulk.return_value = b"\x01"
        with self.assertRaisesRegex(ValueError, "could not complete the write"):
            cart.write_sram(0x8000, save)

    def test_busy_led_covers_the_operation(self):
        transport = Mock()
        cart = SimpleCart(transport=transport)
        with cart.activity() as active:
            self.assertIs(active, cart)
            self.assertEqual(transport.bulk.call_args_list, [call(0x01, b"\x06"), call(0x01, b"\x05")])
        self.assertEqual(transport.bulk.call_args_list[-1], call(0x01, b"\x06"))

    def test_attempts_idle_after_transfer_fails_and_preserves_the_error(self):
        transport = Mock()
        cart = SimpleCart(transport=transport)
        transport.bulk.side_effect = [None, OSError("USB disconnected")]
        with self.assertRaisesRegex(ValueError, "Invalid transfer"):
            with cart.activity():
                raise ValueError("Invalid transfer")
        self.assertEqual(transport.bulk.call_args_list[-1], call(0x01, b"\x06"))
