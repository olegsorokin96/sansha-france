import importlib.util
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('recipient_core',MOD/'sales_core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
class RecipientAddressTests(unittest.TestCase):
    def test_plain_address(self):self.assertEqual(core.single_recipient_address('HELLO@example.com'),'hello@example.com')
    def test_quoted_display_name_with_comma(self):self.assertEqual(core.single_recipient_address('"Shop, Ltd" <buyer@example.com>'),'buyer@example.com')
    def test_two_addresses_rejected_instead_of_silently_truncated(self):
        with self.assertRaises(ValueError):core.single_recipient_address('one@example.com, two@example.com')
    def test_header_injection_rejected(self):
        with self.assertRaises(ValueError):core.single_recipient_address('one@example.com\r\nBcc: other@example.com')
    def test_invalid_address_rejected(self):
        with self.assertRaises(ValueError):core.single_recipient_address('not-an-email')
    def test_empty_is_allowed_for_contact_fallback(self):self.assertEqual(core.single_recipient_address(''),'')
