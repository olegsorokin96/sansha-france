"""Static package checks. Does NOT replace installing on Odoo/PostgreSQL."""
import ast
import csv
import pathlib
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD = ROOT / 'sansha_sales_development'
if not MOD.exists():
    MOD = ROOT / 'odoo_addons' / 'sansha_sales_development'
manifest = ast.literal_eval((MOD / '__manifest__.py').read_text())
ids = set()
models = set()
methods = {}
inherited_methods = set()
for p in MOD.rglob('*.py'):
    tree = ast.parse(p.read_text(), filename=str(p))
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == 'Many2one'):
            continue
        kw = {k.arg: k.value for k in call.keywords if k.arg}
        comodel = call.args[0] if call.args else kw.get('comodel_name')
        if not isinstance(comodel, ast.Constant) or comodel.value not in ('ir.model', 'ir.model.fields'):
            continue
        ondelete = ast.literal_eval(kw['ondelete']) if 'ondelete' in kw else ('restrict' if 'required' in kw and ast.literal_eval(kw['required']) else 'set null')
        assert ondelete != 'restrict', f'{p}: Odoo metadata Many2one cannot use ondelete=restrict'
        assert not (ondelete == 'set null' and 'required' in kw and ast.literal_eval(kw['required'])), f'{p}: required metadata link cannot use set null'
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            inherited_methods.update(n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
            model = None
            for child in node.body:
                if isinstance(child, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_name' for t in child.targets):
                    model = ast.literal_eval(child.value)
            if model:
                models.add(model)
                methods[model] = {n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
refs = []
buttons = []
for file in manifest['data']:
    path = MOD / file
    assert path.is_file(), file
    if path.suffix != '.xml':
        continue
    root = ET.parse(path).getroot()
    for el in root.iter():
        if el.get('id'):
            assert el.get('id') not in ids, 'Duplicate external ID: ' + el.get('id')
            ids.add(el.get('id'))
        if el.get('ref') and '.' not in el.get('ref'):
            refs.append(el.get('ref'))
        if el.tag == 'field' and el.get('name') == 'arch':
            for b in el.iter('button'):
                if b.get('type') == 'object':
                    buttons.append(b.get('name'))
for ref in refs:
    assert ref in ids or ref.startswith('model_'), 'Unresolved local reference: ' + ref
all_methods = set().union(*methods.values()) | inherited_methods
for method in buttons:
    assert method in all_methods, 'Missing button method: ' + method
with (MOD / 'security/ir.model.access.csv').open() as f:
    accesses = list(csv.DictReader(f))
for row in accesses:
    model_id = row['model_id:id']
    assert model_id in {'model_' + m.replace('.', '_') for m in models}, model_id
    assert row['group_id:id'] in ids, row['group_id:id']
    assert row['group_id:id'], 'Public model access is not intended'
print('PASS: Python syntax, XML parse, manifest files, local IDs, ACL model references and object buttons; metadata deletion policies')
print('Models:', ', '.join(sorted(models)))
print('Odoo installation/integration tests: NOT RUN (runtime unavailable locally)')
