from datetime import timedelta
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from ..models.calculation import calculate


@tagged('post_install', '-at_install')
class TestPlanner(TransactionCase):
    def _mapping_defaults(self):
        source = self.env['ir.model.fields']._get('product.template', 'categ_id')
        return {key: source.id for key in ('family_field_id', 'report_category_field_id', 'minor_category_field_id')}

    def test_quantity_examples(self):
        self.assertEqual(calculate(20, 60, 180, 50, 0, 0, 'onhand')['order'], 10)
        self.assertEqual(calculate(20, 60, 180, 50, 20, 0, 'incoming')['order'], 0)
        self.assertEqual(calculate(20, 60, 180, 50, 0, 20, 'forecast')['order'], 10)
        self.assertEqual(calculate(20, 60, 180, 50, 0, 80, 'forecast')['order'], 30)

    def test_custom_days(self):
        plan = self.env['sansha.inventory.plan'].new({'horizon': 'days', 'custom_days': 137})
        today = fields.Date.context_today(plan)
        self.assertEqual(plan._target_date(today), today + timedelta(days=137))

    def test_invalid_history(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        today = fields.Date.context_today(self.env.user)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['sansha.inventory.plan'].create({**self._mapping_defaults(), 'warehouse_id': warehouse.id,
                'analysis_start': today, 'analysis_end': today - timedelta(days=1)})

    def test_export_saved_rows_and_factory_quantity(self):
        import base64
        from io import BytesIO
        import zipfile
        from xml.etree import ElementTree as ET
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        product = self.env['product.product'].create({'name': '=Safe product name', 'is_storable': True})
        plan = self.env['sansha.inventory.plan'].create({**self._mapping_defaults(), 'warehouse_id': warehouse.id})
        line = self.env['sansha.inventory.plan.line'].create({'plan_id': plan.id,
            'product_id': product.id, 'product_name': '=Safe product name', 'to_order': 10,
            'factory_qty': 7, 'unit_cost': 2, 'sale_price': 5, 'family': 'Shoes'})
        plan.write({'state': 'calculated'})
        action = plan.action_export_excel()
        self.assertIn('download=true', action['url'])
        with zipfile.ZipFile(BytesIO(base64.b64decode(plan.export_file))) as z:
            wb = z.read('xl/workbook.xml').decode()
            self.assertIn('Inventory Analysis', wb)
            self.assertIn('Factory Order', wb)
            self.assertIn('Plan Details', wb)
            xml = ET.fromstring(z.read('xl/worksheets/sheet2.xml'))
            ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            qty = xml.find(".//s:c[@r='G6']/s:v", ns)
            self.assertEqual(float(qty.text), 7)
            self.assertFalse(xml.findall('.//s:f', ns))
        line.factory_qty = 0
        with self.assertRaises(ValidationError):
            plan.action_export_factory()
        plan.stock_basis = 'onhand'
        self.assertEqual(plan.state, 'draft')
        with self.assertRaises(ValidationError):
            plan.action_export_excel()

    def test_zero_activity_and_archived_skus(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        products = self.env['product.product'].create([
            {'name': 'Planner empty SKU', 'is_storable': True},
            {'name': 'Planner archived empty SKU', 'is_storable': True},
        ])
        products[1].active = False
        plan = self.env['sansha.inventory.plan'].create({**self._mapping_defaults(), 'warehouse_id': warehouse.id,
            'product_ids': [(6, 0, products.ids)], 'include_archived': True})
        plan.action_calculate()
        self.assertEqual(set(plan.line_ids.product_id.ids), set(products.ids))
        self.assertEqual(plan.analyzed_sku_count, 2)
        self.assertEqual(sum(plan.line_ids.mapped('to_order')), 0)
        self.assertEqual(len(plan.line_ids.filtered('is_archived')), 1)
        plan.include_archived = False
        plan.action_calculate()
        self.assertEqual(plan.line_ids.product_id, products[0])
