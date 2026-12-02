import ast
import importlib.util
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('blank_rules',MOD/'core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

class BlankClassificationTests(unittest.TestCase):
    def test_blanks_and_other_purchases_allow_customer(self):
        merged=core.merge_sales([{'has_sales':True,'purchased':set(),'last':False,'unclassified':True}])
        self.assertTrue(core.select_customer({1},merged['purchased'],merged['has_sales'])[0])
    def test_known_selected_category_still_excludes_customer(self):
        merged=core.merge_sales([{'has_sales':True,'purchased':{1},'last':False,'unclassified':True}])
        self.assertFalse(core.select_customer({1},merged['purchased'],merged['has_sales'])[0])
    def test_duplicate_known_purchase_wins_over_blank_duplicate(self):
        merged=core.merge_sales([{'has_sales':True,'purchased':set(),'last':False,'unclassified':True},
                                 {'has_sales':True,'purchased':{1},'last':False,'unclassified':False}])
        self.assertFalse(core.select_customer({1},merged['purchased'],merged['has_sales'])[0])
    def test_missing_mode_preserves_partial_category_logic(self):
        self.assertEqual(core.select_customer({1,2},{1},True,'missing','active'),(True,{2}))
    def test_clients_without_purchases_still_fail_active_scope(self):
        self.assertFalse(core.select_customer({1},set(),False,'none','active')[0])
    def test_generator_never_consults_the_legacy_exclusion_flag(self):
        tree=ast.parse((MOD/'models/campaign.py').read_text())
        generate=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='action_generate')
        attributes=[n.attr for n in ast.walk(generate) if isinstance(n,ast.Attribute)]
        self.assertNotIn('exclude_unclassified',attributes)
    def test_exclusion_checkbox_removed_from_campaign_form(self):
        tree=ET.parse(MOD/'views/campaign_views.xml')
        self.assertFalse(tree.findall(".//field[@name='exclude_unclassified']"))
