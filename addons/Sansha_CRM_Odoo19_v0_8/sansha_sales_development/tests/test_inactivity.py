from unittest.mock import patch
from dateutil.relativedelta import relativedelta
from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install', '-at_install', 'sansha_sales_development')
class TestInactivity(TestCampaign):
    def scan(self):
        model = self.env['sansha.crm.inactivity'].sudo()
        # Never dispatch notifications while running regression tests.
        with patch.object(type(model), '_notify_team', autospec=True):
            model._cron_scan()
        return model.search([('company_id', '=', self.company.id), ('account_key', '=', 'code:W-SD-001')])

    def test_calendar_boundary_duplicate_and_reactivation(self):
        cutoff = fields.Date.context_today(self.env.user) - relativedelta(months=3)
        self.sale(self.p2, self.other, dt=str(cutoff) + ' 12:00:00')
        self.p2.active = False
        alert = self.scan()
        self.assertEqual(len(alert), 1)
        self.assertEqual(alert.state, 'open')
        self.assertEqual(self.scan(), alert)
        order = self.sale(self.p1, self.other, dt=fields.Datetime.now())
        self.assertEqual(self.scan().state, 'resolved')
        order.date_order = str(cutoff) + ' 12:00:00'
        self.assertEqual(self.scan().state, 'open')

    def test_shared_claim_and_immutable_fields(self):
        old = fields.Date.context_today(self.env.user) - relativedelta(months=4)
        self.sale(self.p1, self.other, dt=str(old) + ' 12:00:00')
        alert = self.scan().with_user(self.employee)
        self.assertTrue(alert.with_user(self.other_employee).search([('id', '=', alert.id)]))
        alert.action_claim()
        self.assertEqual(alert.claimed_by_id, self.employee)
        with self.assertRaises(UserError):
            alert.with_user(self.other_employee).action_claim()
        with self.assertRaises(AccessError):
            alert.with_user(self.other_employee).action_release()
        with self.assertRaises(AccessError):
            alert.write({'last_order_date': fields.Datetime.now()})
        alert.action_release()
        self.assertEqual(alert.state, 'open')

    def test_recent_quotation_does_not_close_alert(self):
        old = fields.Date.context_today(self.env.user) - relativedelta(months=4)
        self.sale(self.p1, self.other, dt=str(old) + ' 12:00:00')
        self.sale(self.p1, self.other, confirmed=False, dt=fields.Datetime.now())
        self.assertEqual(self.scan().state, 'open')
        with self.assertRaises(AccessError):
            self.env['sansha.crm.inactivity'].with_user(self.employee)._cron_scan()
