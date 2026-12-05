import unittest
from unittest.mock import Mock, call

from efa import SimpleCart


class UsbActivityTests(unittest.TestCase):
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
