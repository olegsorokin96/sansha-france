"""Exercise the actual field-search callbacks with Odoo 19's OrderedSet type.

This tests callback logic, not the database ORM. Native search/optimizer tests
are also included in tests/test_work.py for execution on an Odoo server.
"""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from odoo_orderedset_fixture import OrderedSet

ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists(): MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('search_work_core',MOD/'work_core.py')
core=importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

def callback(name):
    tree=ast.parse((MOD/'models/work.py').read_text())
    method=next(n for c in tree.body if isinstance(c,ast.ClassDef) and c.name=='Opportunity' for n in c.body if isinstance(n,ast.FunctionDef) and n.name==name)
    method.decorator_list=[]
    module=ast.Module(body=[method],type_ignores=[])
    scope={'search_values':core.search_values,'matches_search':core.matches_search,'UserError':ValueError,'_':lambda text:text}
    exec(compile(ast.fix_missing_locations(module),'work-search-callback','exec'),scope)
    return scope[name]

class Records:
    def __init__(self,items): self.items=items
    def search(self,domain):
        assert domain==[], 'Callback must search the authorized model without bypassing rules'
        return self
    def filtered(self,predicate): return Records([r for r in self.items if predicate(r)])
    @property
    def ids(self): return [r.id for r in self.items]

class SearchFilterTests(unittest.TestCase):
    def setUp(self):
        self.records=Records([SimpleNamespace(id=1,work_status='today',priority=40),SimpleNamespace(id=2,work_status='overdue',priority=70),SimpleNamespace(id=3,work_status='missing',priority=0)])
        self.queue=callback('_search_work_status')
        self.priority=callback('_search_priority')

    def test_exact_unhashable_odoo_container(self):
        value=OrderedSet(['today'])
        with self.assertRaises(TypeError): hash(value)
        self.assertEqual(self.queue(self.records,'in',value),[('id','in',[1])])
    def test_odoo_container_with_several_statuses(self):
        self.assertEqual(self.queue(self.records,'in',OrderedSet(['today','overdue'])),[('id','in',[1,2])])
    def test_negative_odoo_container(self):
        self.assertEqual(self.queue(self.records,'not in',OrderedSet(['today'])),[('id','not in',[1])])
    def test_scalar_string_is_not_split_into_characters(self):
        self.assertEqual(self.queue(self.records,'=','today'),[('id','in',[1])])
    def test_legacy_and_other_iterable_containers(self):
        for value in (['today'],('today',),{'today'},frozenset(['today']),iter(['today'])):
            with self.subTest(container=type(value).__name__):
                self.assertEqual(self.queue(self.records,'in',value),[('id','in',[1])])
    def test_empty_container_matches_nothing(self):
        self.assertEqual(self.queue(self.records,'in',OrderedSet()),[('id','in',[])])
    def test_empty_negative_container_excludes_nothing(self):
        self.assertEqual(self.queue(self.records,'not in',OrderedSet()),[('id','not in',[])])
    def test_false_selection_value(self):
        self.assertEqual(self.queue(self.records,'in',OrderedSet([False])),[('id','in',[])])
    def test_normalized_priority_equality(self):
        self.assertEqual(self.priority(self.records,'in',OrderedSet([40])),[('id','in',[1])])
    def test_priority_negative_membership(self):
        self.assertEqual(self.priority(self.records,'not in',OrderedSet([40,70])),[('id','in',[3])])
    def test_priority_range_preserved(self):
        self.assertEqual(self.priority(self.records,'>=',40),[('id','in',[1,2])])
    def test_scalar_priority_equality(self):
        self.assertEqual(self.priority(self.records,'=',40),[('id','in',[1])])
    def test_empty_priority_membership(self):
        self.assertEqual(self.priority(self.records,'in',OrderedSet()),[('id','in',[])])
    def test_unsupported_operators_have_a_clear_error(self):
        for callback_fn in (self.queue,self.priority):
            with self.assertRaises(ValueError): callback_fn(self.records,'like','today')
