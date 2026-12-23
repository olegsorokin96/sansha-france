from unittest.mock import patch
from dateutil.relativedelta import relativedelta
from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install', '-at_install', 'sansha_sales_development')
class TestInactivity(TestCampaign):
    def listed(self, months):
        model = self.env['sansha.crm.inactivity'].with_user(self.employee)
        action = model.action_open_period(months)
        return model.search(action['domain'])

    def test_menu_actions_run_for_read_only_crm_employee(self):
        for months in (3, 6, 12):
            action = self.env.ref('sansha_sales_development.action_inactivity_%s' % months)
            result = action.with_user(self.employee).run()
            self.assertEqual(result['res_model'], 'sansha.crm.inactivity')
            self.env['sansha.crm.inactivity'].with_user(self.employee).search(result['domain'])
        self.assertFalse(self.env['sansha.crm.inactivity'].with_user(self.employee).has_access('write'))

    def test_calendar_periods_and_prefixes(self):
        today = fields.Date.context_today(self.env.user)
        partners = self.env['res.partner'].create([
            {'name': 'WS test '+code, 'ref': code} for code in ('W3', 'S6', 'W12', 'C99', 'X99')])
        for partner, months in zip(partners, (3, 6, 12, 12, 12)):
            self.sale(partner, self.other, dt=str(today-relativedelta(months=months))+' 23:59:59')
        for period, wanted in ((3, partners[:1]), (6, partners[1:2]), (12, partners[2:3])):
            found = self.listed(period).filtered(lambda a: a.partner_id in partners)
            self.assertEqual(set(found.partner_id.ids), set(wanted.ids))

    def test_duplicate_latest_order_and_archival(self):
        old = fields.Date.context_today(self.env.user)-relativedelta(months=4)
        self.sale(self.p2, self.other, dt=str(old)+' 12:00:00')
        self.p2.active = False
        self.assertIn('code:W-SD-001', self.listed(3).mapped('account_key'))
        self.sale(self.p1, self.other, dt=fields.Datetime.now())
        self.assertNotIn('code:W-SD-001', self.listed(3).mapped('account_key'))

    def test_scan_notify_and_manual_refresh_send_nothing(self):
        model = self.env['sansha.crm.inactivity'].sudo()
        with patch.object(type(model), 'message_notify', side_effect=AssertionError('No notifications')):
            self.assertFalse(model._cron_scan())
            self.assertFalse(model._notify_team())
            self.listed(3)
        cron = self.env.ref('sansha_sales_development.cron_sd_inactivity')
        cron.active = True
        model._disable_inactivity_cron()
        self.assertFalse(cron.active)

    def test_company_boundary_and_plain_user_denied(self):
        other = self.env['res.company'].create({'name':'Inactivity other company'})
        p = self.env['res.partner'].create({'name':'Foreign W','ref':'W-FOREIGN','company_id':other.id})
        self.env['sansha.crm.inactivity'].sudo().create({'name':p.name,'partner_id':p.id,
            'company_id':other.id,'account_key':'code:W-FOREIGN','last_order_date':'2020-01-01 00:00:00'})
        self.assertNotIn(p, self.listed(3).partner_id)
        public = self.env.ref('base.public_user')
        with self.assertRaises(AccessError):
            self.env['sansha.crm.inactivity'].with_user(public).action_open_period(3)
