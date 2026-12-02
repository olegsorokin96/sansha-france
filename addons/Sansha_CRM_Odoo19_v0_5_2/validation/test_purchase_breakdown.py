import importlib.util
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('breakdown_core',MOD/'work_core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

def line(category='Tights',unit='Units',category_id=1,uom_id=1,quantity=2):
    return dict(category_id=category_id,category_label=category,uom_id=uom_id,uom_label=unit,quantity=quantity)

class PurchaseBreakdownTests(unittest.TestCase):
    def test_false_category_with_normal_category(self):
        rows=core.purchase_breakdown([line(),line(category=False,category_id=False)])
        self.assertIn(('Unclassified category',2,'Units'),rows)
        self.assertIn(('Tights',2,'Units'),rows)
    def test_false_unit_with_normal_unit(self):
        rows=core.purchase_breakdown([line(),line(unit=False,uom_id=False)])
        self.assertIn(('Tights',2,'Unspecified unit'),rows)
    def test_both_names_missing(self):
        self.assertEqual(core.purchase_breakdown([line(category=False,unit=False,category_id=False,uom_id=False)]),[('Unclassified category',2,'Unspecified unit')])
    def test_none_and_whitespace_names(self):
        for category,unit in [(None,None),('',''),('   ','  ')]:
            with self.subTest(category=category):
                self.assertEqual(core.purchase_breakdown([line(category=category,unit=unit)]),[('Unclassified category',2,'Unspecified unit')])
    def test_quantities_add_for_same_category_and_unit_ids(self):
        self.assertEqual(core.purchase_breakdown([line(quantity=2),line(quantity=3)]),[('Tights',5,'Units')])
    def test_identical_display_names_do_not_merge_different_units(self):
        self.assertEqual(len(core.purchase_breakdown([line(),line(uom_id=2)])),2)
    def test_identical_names_do_not_merge_different_categories(self):
        self.assertEqual(len(core.purchase_breakdown([line(),line(category_id=2)])),2)
    def test_empty_history(self):
        self.assertEqual(core.purchase_breakdown([]),[])
    def test_generator_and_stable_order(self):
        rows=core.purchase_breakdown(item for item in [line(category='Zebra',category_id=2),line(category='alpha'),line(category=False,category_id=3)])
        self.assertEqual([r[0] for r in rows],['alpha','Unclassified category','Zebra'])
    def test_quantity_preserved_when_names_missing(self):
        rows=core.purchase_breakdown([line(unit=False,quantity=1.5),line(unit=False,quantity=0.25)])
        self.assertEqual(rows,[('Tights',1.75,'Unspecified unit')])
