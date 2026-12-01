"""Regression checks for deletion permissions, history filters and logo layout."""
import ast
import csv
import pathlib
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD = ROOT / 'sansha_sales_development'
if not MOD.exists():
    MOD = ROOT / 'odoo_addons' / 'sansha_sales_development'

class CleanupConfiguration(unittest.TestCase):
    def test_manager_only_delete_permissions(self):
        with (MOD / 'security/ir.model.access.csv').open() as stream:
            rows = {r['id']: r for r in csv.DictReader(stream)}
        for model in ('campaign', 'opportunity'):
            self.assertEqual(rows['access_' + model + '_manager']['perm_unlink'], '1')
            other = [r for key, r in rows.items() if key.startswith('access_' + model + '_') and not key.endswith('_manager')]
            self.assertTrue(other)
            self.assertTrue(all(r['perm_unlink'] == '0' for r in other))

    def test_history_filters_and_delete_views(self):
        for filename, model in (('campaign_views.xml', 'campaign'), ('opportunity_views.xml', 'opportunity')):
            tree = ET.parse(MOD / 'views' / filename)
            form = tree.find(".//record[@id='view_" + model + "_form']/field[@name='arch']/form")
            self.assertEqual(form.get('delete'), 'true')
            self.assertTrue(tree.findall(".//filter[@name='open_campaigns']"))
            self.assertTrue(tree.findall(".//filter[@name='closed_campaigns']"))
        tree = ET.parse(MOD / 'views/opportunity_views.xml')
        source = tree.find(".//field[@name='member_partner_ids']/list")
        self.assertEqual(source.get('delete'), 'false')
        for action in ('action_opportunities', 'action_my_opportunities', 'action_unassigned'):
            context = tree.find(".//record[@id='" + action + "']/field[@name='context']")
            self.assertEqual(ast.literal_eval(context.text)['search_default_open_campaigns'], 1)

    def test_square_logo_preserves_wordmark(self):
        tree = ET.parse(MOD / 'static/description/icon_square.svg')
        self.assertEqual(tree.getroot().get('viewBox'), '0 0 128 128')
        image = tree.find('{http://www.w3.org/2000/svg}image')
        self.assertEqual(image.get('preserveAspectRatio'), 'xMidYMid meet')
        self.assertTrue(image.get('{http://www.w3.org/1999/xlink}href').startswith('data:image/png;base64,'))
