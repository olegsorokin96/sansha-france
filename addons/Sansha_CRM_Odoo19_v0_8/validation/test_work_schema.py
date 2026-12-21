"""Static installation checks; native ORM tests remain a separate required check."""
import ast
import pathlib
import unittest
import xml.etree.ElementTree as ET

ROOT=pathlib.Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists(): MOD=ROOT/'odoo_addons/sansha_sales_development'

class WorkSchemaTests(unittest.TestCase):
    def test_custom_model_fields_in_views_exist(self):
        models={}
        parents={}
        for path in MOD.rglob('*.py'):
            if 'tests' in path.parts: continue
            for cls in ast.walk(ast.parse(path.read_text())):
                if not isinstance(cls, ast.ClassDef): continue
                assignments={n.targets[0].id:n.value for n in cls.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name)}
                name=assignments.get('_name',assignments.get('_inherit'))
                if not isinstance(name,ast.Constant) or not isinstance(name.value,str): continue
                inherited=assignments.get('_inherit')
                if isinstance(inherited,ast.Constant) and isinstance(inherited.value,str):
                    parents.setdefault(name.value,set()).add(inherited.value)
                elif isinstance(inherited,(ast.List,ast.Tuple)):
                    parents.setdefault(name.value,set()).update(n.value for n in inherited.elts if isinstance(n,ast.Constant) and isinstance(n.value,str))
                fields=models.setdefault(name.value,{})
                for key,call in assignments.items():
                    if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and isinstance(call.func.value,ast.Name) and call.func.value.id=='fields':
                        comodel=call.args[0].value if call.args and isinstance(call.args[0],ast.Constant) else None
                        if call.func.attr not in ('Many2one','One2many','Many2many'): comodel=None
                        fields[key]=comodel
        for _round in range(len(models)):
            for model,base_names in parents.items():
                for base in base_names:
                    if base!=model:
                        for key,value in models.get(base,{}).items(): models[model].setdefault(key,value)
        common={'id','display_name','create_uid','create_date','write_uid','write_date','activity_ids','message_ids','message_follower_ids','message_partner_ids'}
        def check(element,model):
            for node in element:
                if node.tag=='field':
                    name=node.get('name')
                    if model in models and model.startswith('sansha.') and name not in common:
                        self.assertIn(name,models[model],f'{model}.{name}')
                    target=models.get(model,{}).get(name)
                    check(node,target)
                else: check(node,model)
        for path in (MOD/'views').glob('*.xml'):
            for record in ET.parse(path).findall('.//record'):
                model=record.find("field[@name='model']")
                arch=record.find("field[@name='arch']")
                if model is not None and arch is not None: check(arch,model.text)
        for path in (MOD/'wizard').glob('*.xml'):
            for record in ET.parse(path).findall('.//record'):
                model=record.find("field[@name='model']");arch=record.find("field[@name='arch']")
                if model is not None and arch is not None: check(arch,model.text)

    def test_background_jobs_are_opt_in(self):
        tree=ET.parse(MOD/'data/work_cron.xml')
        self.assertEqual(tree.find(".//record/field[@name='active']").get('eval'),'False')

    def test_all_new_business_models_have_company_and_owner_rules(self):
        tree=ET.parse(MOD/'security/rules.xml')
        for model in ('contact','commitment','discount'):
            for rule in ('company','user','manager'):
                self.assertIsNotNone(tree.find(".//record[@id='rule_"+model+'_'+rule+"']"))
