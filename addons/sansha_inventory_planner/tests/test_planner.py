from datetime import timedelta
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from ..models.calculation import calculate


@tagged('post_install', '-at_install')
class TestPlanner(TransactionCase):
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
            self.env['sansha.inventory.plan'].create({'warehouse_id': warehouse.id,
                'analysis_start': today, 'analysis_end': today - timedelta(days=1)})
