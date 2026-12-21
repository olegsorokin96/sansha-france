"""Exercise actual catalog import and classification reader without an Odoo ORM.

The fake repositories model only catalog/product access; native ORM tests are
provided separately for field switching, constraints and audience generation.
"""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('classification_core',MOD/'core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

def extract(path,name,scope):
    tree=ast.parse(path.read_text())
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(path),'exec'),scope)
    return scope[name]
reader=extract(MOD/'models/report_category.py','report_value',{'normalise_report_text':core.normalise_report_text})
load_catalog=extract(MOD/'models/campaign.py','_load_classification_values',{'report_value':reader,'UserError':ValueError,'_':lambda value:value})

class Product:
    def __init__(self,id,**values):self.id=id;self.values=values;self.product_tmpl_id=self
    def __getitem__(self,key):return self.values.get(key,False)
class Field:
    def __init__(self,id,name,kind='char',model='product.product'):
        self.id,self.name,self.ttype,self.model,self.store=id,name,kind,model,True
    def sudo(self):return self
    def ensure_one(self):pass
class Catalog:
    def __init__(self):self.rows=[]
    def search(self,domain):
        field_id=domain[0][2]
        return [r for r in self.rows if r.source_field_id==field_id]
    def create(self,values):
        self.rows.extend(SimpleNamespace(**v) for v in values)
class Products:
    def __init__(self,products):self.products=products;self.context={}
    def with_context(self,**ctx):self.context.update(ctx);return self
    def search(self,domain,limit,order):return [p for p in self.products if p.id>domain[0][2]][:limit]
class Env:
    def __init__(self,products):
        self.catalog=Catalog();self.products=Products(products);self.locks=[]
        self.cr=SimpleNamespace(execute=lambda sql,args:self.locks.append((sql,args)))
    def __getitem__(self,name):return {'sansha.report.category':self.catalog,'product.product':self.products}[name]
class Campaign:
    def __init__(self,products):self.env=Env(products)
    def _manager(self):pass

class ClassificationCatalogTests(unittest.TestCase):
    def test_family_and_minor_values_are_isolated_by_source_field(self):
        campaign=Campaign([Product(1,family='Ballet',minor='Ballet')])
        self.assertEqual(load_catalog(campaign,Field(10,'family')),(1,1))
        self.assertEqual(load_catalog(campaign,Field(20,'minor')),(1,1))
        self.assertEqual({r.source_field_id for r in campaign.env.catalog.rows},{10,20})
    def test_switch_and_refresh_are_idempotent(self):
        campaign=Campaign([Product(1,family='Duval'),Product(2,family='Duval')]);field=Field(10,'family')
        self.assertEqual(load_catalog(campaign,field),(1,1))
        self.assertEqual(load_catalog(campaign,field),(0,1))
        self.assertEqual(len(campaign.env.catalog.rows),1)
    def test_blank_values_do_not_create_empty_categories(self):
        campaign=Campaign([Product(1,family=False),Product(2,family='  ')])
        self.assertEqual(load_catalog(campaign,Field(10,'family')),(0,0))
    def test_template_classification_is_read_from_template(self):
        variant=Product(1,family='Wrong variant value');variant.product_tmpl_id=Product(30,family='Template Family')
        campaign=Campaign([variant])
        self.assertEqual(load_catalog(campaign,Field(10,'family',model='product.template')),(1,1))
        self.assertEqual(campaign.env.catalog.rows[0].name,'Template Family')
    def test_case_and_whitespace_variants_do_not_duplicate_values(self):
        campaign=Campaign([Product(1,family=' Duval '),Product(2,family='duval')])
        self.assertEqual(load_catalog(campaign,Field(10,'family')),(1,1))
    def test_refresh_includes_archived_products_and_locks_source_field(self):
        campaign=Campaign([Product(1,family='Family')])
        load_catalog(campaign,Field(10,'family'))
        self.assertFalse(campaign.env.products.context['active_test'])
        self.assertEqual(campaign.env.locks[0][1],[10])
    def test_relational_labels_can_refresh_without_changing_keys(self):
        field=Field(10,'family',kind='many2one');field.relation='product.category'
        value=SimpleNamespace(id=7,display_name='Old Family')
        campaign=Campaign([Product(1,family=value)])
        load_catalog(campaign,field);key=campaign.env.catalog.rows[0].key
        value.display_name='New Family'
        self.assertEqual(load_catalog(campaign,field),(0,1))
        self.assertEqual(campaign.env.catalog.rows[0].key,key)
        self.assertEqual(campaign.env.catalog.rows[0].name,'New Family')
    def test_unsupported_field_fails_before_scanning(self):
        campaign=Campaign([Product(1,family=1)])
        with self.assertRaises(ValueError):load_catalog(campaign,Field(10,'family',kind='float'))
        self.assertFalse(campaign.env.locks)
