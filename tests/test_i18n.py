from string import Formatter
import unittest

from efa import read_hex
from efa_i18n import portuguese_catalog, set_language, tr


class TranslationTests(unittest.TestCase):
    def tearDown(self):
        set_language("en")

    def test_unknown_language_falls_back_to_english(self):
        set_language("unsupported")
        self.assertEqual(tr("Activity log"), "Activity log")

    def test_backend_errors_follow_the_selected_language(self):
        set_language("en")
        with self.assertRaisesRegex(ValueError, "Invalid Intel HEX at line 1"):
            list(read_hex(b"bad record"))
        set_language("pt-BR")
        with self.assertRaisesRegex(ValueError, "Intel HEX inválido na linha 1"):
            list(read_hex(b"bad record"))

    def test_catalog_preserves_error_and_status_placeholders(self):
        formatter = Formatter()
        for english, portuguese in portuguese_catalog().items():
            with self.subTest(message=english):
                source = {part[1:] for part in formatter.parse(english) if part[1] is not None}
                translation = {part[1:] for part in formatter.parse(portuguese) if part[1] is not None}
                self.assertEqual(source, translation)
