import csv
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists():MOD=ROOT/'odoo_addons/sansha_sales_development'

class SalesToolsSecurityTests(unittest.TestCase):
    def test_company_and_owner_rules_exist_for_every_work_item(self):
        tree=ET.parse(MOD/'security/rules.xml')
        for model in ('person','offer','sample','interview','interview_answer'):
            for scope in ('company','user','manager'):
                self.assertIsNotNone(tree.find(".//record[@id='rule_"+model+'_'+scope+"']"))
    def test_employees_cannot_change_conversation_scripts(self):
        with (MOD/'security/ir.model.access.csv').open() as f:rows={r['id']:r for r in csv.DictReader(f)}
        for model in ('playbook','playbook_question'):
            row=rows['access_'+model+'_user']
            self.assertEqual((row['perm_read'],row['perm_write'],row['perm_create'],row['perm_unlink']),('1','0','0','0'))
    def test_operational_work_item_deletion_is_manager_only(self):
        with (MOD/'security/ir.model.access.csv').open() as f:rows={r['id']:r for r in csv.DictReader(f)}
        for model in ('person','offer','sample','interview','interview_answer'):
            self.assertEqual(rows['access_'+model+'_user']['perm_unlink'],'0')
            self.assertEqual(rows['access_'+model+'_manager']['perm_unlink'],'1')
    def test_purchase_recommendations_do_not_elevate_sales_access(self):
        source=(MOD/'models/insights.py').read_text()
        self.assertNotIn('.sudo(',source)
    def test_email_history_contains_odoo_outgoing_email_type(self):
        source=(MOD/'models/correspondence.py').read_text()
        self.assertIn("['email','email_outgoing','out_of_office']",source)
