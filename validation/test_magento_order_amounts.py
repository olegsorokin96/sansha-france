"""Run with python -m unittest discover -s validation -p test_magento_order_amounts.py."""
import ast
import importlib.util
from pathlib import Path
import unittest
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1] / 'addons/odoo_magento2_ept/models/order_amounts.py'
spec = importlib.util.spec_from_file_location('order_amounts', SOURCE)
amounts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(amounts)


class MagentoAmountsTest(unittest.TestCase):
    def assert_amounts(self, source, quantity, included, price, discount, allocated, base=False):
        actual = amounts.line_amounts(source, quantity, base, included)
        for actual_value, expected in zip(actual, (price, discount, allocated)):
            self.assertAlmostEqual(actual_value, expected, places=7)

    def test_france_twenty_percent(self):
        item = {'price': 100, 'price_incl_tax': 120, 'row_total': 100,
                'row_total_incl_tax': 120, 'tax_amount': 20}
        self.assert_amounts(item, 1, False, 100, 0, 0)
        self.assert_amounts(item, 1, True, 120, 0, 0)

    def test_germany_nineteen_percent_reward_discount_including_tax(self):
        item = {'row_total': 100, 'row_total_incl_tax': 119,
                'discount_amount': 11.90, 'discount_tax_compensation_amount': 1.90,
                'tax_amount': 17.10}
        self.assert_amounts(item, 1, False, 100, 10, 11.90)
        self.assert_amounts(item, 1, True, 119, 10, 11.90)

    def test_discount_excluding_tax(self):
        item = {'row_total': 200, 'row_total_incl_tax': 240,
                'discount_amount': 20, 'tax_amount': 36}
        self.assert_amounts(item, 2, False, 100, 10, 20)
        self.assert_amounts(item, 2, True, 120, 10, 20)

    def test_zero_vat_b2b_and_explicit_zero_price(self):
        item = {'row_total': 100, 'row_total_incl_tax': 100,
                'discount_amount': 10, 'tax_amount': 0}
        self.assert_amounts(item, 1, False, 100, 10, 10)
        self.assert_amounts({'row_total': 0, 'price': 50}, 1, False, 0, 0, 0)

    def test_currency_and_quantity(self):
        item = {'row_total': 50, 'row_total_incl_tax': 60,
                'base_row_total': 200, 'base_row_total_incl_tax': 240,
                'base_discount_amount': 20, 'base_tax_amount': 36}
        self.assert_amounts(item, 2, False, 100, 10, 20, base=True)
        self.assert_amounts(item, 2, False, 25, 0, 0)

    def test_configurable_parent_lookup(self):
        parent = {'product_type': 'configurable', 'item_id': 1, 'row_total': 30}
        child = {'parent_item_id': 1, 'row_total': 0}
        self.assertEqual(amounts.priced_item({'items': [child, parent]}, child), parent)
        self.assertEqual(amounts.priced_item({}, {'parent_item': parent}), parent)
        self.assertEqual(amounts.priced_item({}, child), child)

    def test_shipping_vat_and_discount(self):
        source = amounts.shipping_item({'shipping_amount': 9.76, 'shipping_incl_tax': 11.61,
                                        'shipping_tax_amount': 1.85})
        self.assert_amounts(source, 1, False, 9.76, 0, 0)
        self.assert_amounts(source, 1, True, 11.61, 0, 0)
        source = amounts.shipping_item({'shipping_amount': 10, 'shipping_incl_tax': 12,
            'shipping_discount_amount': 2.4, 'shipping_discount_tax_compensation_amount': .4,
            'shipping_tax_amount': 1.6})
        self.assert_amounts(source, 1, False, 10, 20, 2.4)
        self.assert_amounts(source, 1, True, 12, 20, 2.4)

    def test_header_discount_not_counted_twice(self):
        self.assertEqual(amounts.unallocated_discount({'discount_amount': -2}, 2), 0)
        self.assertEqual(amounts.unallocated_discount({'discount_amount': 0}, 2), 0)
        self.assertEqual(amounts.unallocated_discount({'discount_amount': -3}, 2), 1)
        self.assertEqual(amounts.unallocated_discount({'base_discount_amount': -6}, 4, True), 2)

    def test_row_total_preferred_over_rounded_unit_price(self):
        self.assert_amounts({'row_total': 9.99, 'price': 3.34}, 3, False, 3.33, 0, 0)

    def test_missing_row_total_fallback_to_unit_price(self):
        self.assert_amounts({'price': 10, 'price_incl_tax': 12}, 2, False, 10, 0, 0)
        self.assert_amounts({'price': 10, 'price_incl_tax': 12}, 2, True, 12, 0, 0)

class ImportGuardTest(unittest.TestCase):
    def setUp(self):
        # Exercise the actual guard without requiring an Odoo/PostgreSQL runtime.
        tree = ast.parse(SOURCE.with_name('sale_order.py').read_text())
        model = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'SaleOrder')
        guard = next(n for n in model.body if isinstance(n, ast.FunctionDef)
                     and n.name == '_magento_validate_import_amounts')
        namespace = {'currency_value': amounts.currency_value}
        exec(compile(ast.Module(body=[guard], type_ignores=[]), '<guard>', 'exec'), namespace)
        self.guard = namespace[guard.name]
        self.logs = []
        self.deleted = []
        self.currency = SimpleNamespace(compare_amounts=lambda a, b: round(a, 2) != round(b, 2))
        self.order = SimpleNamespace(currency_id=self.currency, amount_total=58.94, amount_tax=9.40,
                                     unlink=lambda: self.deleted.append(True))
        self.item = {'sale_order_id': self.order, 'grand_total': 58.94, 'tax_amount': 9.40,
                     'increment_id': 'example'}
        self.instance = SimpleNamespace(id=1, is_order_base_currency=False)
        self.logger = SimpleNamespace(create_common_log_line_ept=lambda **kw: self.logs.append(kw))
        self.model = SimpleNamespace(_name='sale.order')

    def validate(self):
        return self.guard(self.model, self.item, self.instance, self.logger, 1)

    def test_correct_order_passes(self):
        self.assertTrue(self.validate())
        self.assertFalse(self.logs)
        self.assertFalse(self.deleted)

    def test_known_bad_total_is_rejected(self):
        self.order.amount_total = 72.52
        self.order.amount_tax = 11.58
        self.assertFalse(self.validate())
        self.assertTrue(self.deleted)
        self.assertTrue(self.logs)
        self.assertNotIn('sale_order_id', self.item)

    def test_equal_grand_total_but_wrong_vat_is_rejected(self):
        self.order.amount_tax = 10
        self.assertFalse(self.validate())

    def test_missing_grand_total_is_rejected(self):
        del self.item['grand_total']
        self.assertFalse(self.validate())


if __name__ == '__main__':
    unittest.main()
