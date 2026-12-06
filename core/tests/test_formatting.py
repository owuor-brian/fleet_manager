from django.test import SimpleTestCase

from core.formatting import format_kes, is_valid_mpesa_code, normalise_kenyan_phone, normalise_reference, parse_kes


class FormattingTests(SimpleTestCase):
    def test_kes(self):
        self.assertEqual(format_kes(400_000), "KES 4,000")
        self.assertEqual(format_kes(400_050), "KES 4,000.50")
        self.assertEqual(format_kes(-200_000), "−KES 2,000")
        self.assertEqual(parse_kes("4,000"), 400_000)
        self.assertEqual(parse_kes("KES 4000.5"), 400_050)
        for bad in ("", "0", "-5", "4.123", "abc", None):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_kes(bad))

    def test_phone(self):
        for raw in ("0712345678", "712345678", "254712345678", "+254 712 345 678", "0112345678"):
            with self.subTest(raw=raw):
                self.assertRegex(normalise_kenyan_phone(raw), r"^\+254[17]\d{8}$")
        for bad in ("0812345678", "12345", "", None):
            with self.subTest(bad=bad):
                self.assertIsNone(normalise_kenyan_phone(bad))

    def test_references(self):
        self.assertEqual(normalise_reference(" qgh7 k2lm9p "), "QGH7K2LM9P")
        self.assertTrue(is_valid_mpesa_code("qgh7k2lm9p"))
        self.assertFalse(is_valid_mpesa_code("QGH7K2"))
