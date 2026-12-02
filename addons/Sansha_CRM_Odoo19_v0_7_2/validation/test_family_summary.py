import importlib.util
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('family_core',MOD/'work_core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

def row(family_key,family_label,template,qty,unit=1,unit_name='Pairs',field=50):
    key,label=core.purchase_model_identity(field,family_key,family_label,template,'Variant template',template,'Order line')
    return {'category_id':key,'category_label':label,'quantity':qty,'uom_id':unit,'uom_label':unit_name}

class FamilySummaryTests(unittest.TestCase):
    def test_jb9c_sizes_are_combined_by_family(self):
        rows=[row('char:jb9c','JB9C',size,qty) for size,qty in [(6,2),(8,2),(9,2),(10,1),(11,1)]]
        rows.append(row('char:solo7','SOLO7',21,4))
        self.assertEqual(core.purchase_breakdown(rows),[('JB9C',8,'Pairs'),('SOLO7',4,'Pairs')])
    def test_distinct_units_are_not_summed(self):
        self.assertEqual(len(core.purchase_breakdown([row('char:jb9c','JB9C',1,2),row('char:jb9c','JB9C',2,3,unit=2,unit_name='Boxes')])),2)
    def test_missing_family_uses_template_without_guessing(self):
        key,label=core.purchase_model_identity(50,None,None,10,'JB9C size 8',1,'Line')
        self.assertEqual(key,'template:10')
        self.assertEqual(label,'Family not set — JB9C size 8')
    def test_different_missing_family_templates_stay_separate(self):
        self.assertEqual(len(core.purchase_breakdown([row(None,None,1,2),row(None,None,2,3)])),2)
    def test_unknown_relational_label_is_safe(self):
        self.assertEqual(core.purchase_breakdown([row('relation:family:5',False,1,2)]),[('Unnamed Family',2,'Pairs')])
    def test_identical_display_names_with_different_family_ids_are_separate(self):
        self.assertEqual(len(core.purchase_breakdown([row('relation:f:1','Model',1,2),row('relation:f:2','Model',2,3)])),2)
    def test_mixed_identifier_types_do_not_break_sort(self):
        rows=[{'category_id':False,'category_label':'Same','uom_id':1,'uom_label':'Units','quantity':1},
              {'category_id':'model:1','category_label':'Same','uom_id':1,'uom_label':'Units','quantity':2}]
        self.assertEqual(len(core.purchase_breakdown(rows)),2)
