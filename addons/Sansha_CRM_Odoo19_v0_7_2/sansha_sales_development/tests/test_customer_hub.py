"""Run on Odoo 19/PostgreSQL before deploying this upgrade."""
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install', '-at_install', 'sansha_sales_development')
class TestCustomerHub(TestCampaign):
    def test_archived_duplicate_and_child_messages_are_read_through(self):
        child = self.env['res.partner'].create({'name': 'Buyer', 'parent_id': self.p2.id})
        note = child.message_post(body='Buyer history', subtype_xmlid='mail.mt_note')
        self.p2.active = False
        hub = self.p1.with_user(self.manager)
        self.assertIn(self.p2.id, hub._sd_hub_members().ids)
        self.assertIn(note.id, hub.sd_history_ids.ids)
        self.assertEqual(note.res_id, child.id)
        self.assertEqual(note.model, 'res.partner')

    def test_empty_codes_do_not_merge(self):
        a, b = self.env['res.partner'].create([{'name': 'No code A'}, {'name': 'No code B'}])
        self.assertEqual(a.with_user(self.manager)._sd_hub_members().ids, a.ids)
        self.assertNotIn(b.id, a.with_user(self.manager)._sd_hub_members().ids)

    def test_same_code_in_other_company_is_excluded(self):
        other = self.env['res.company'].create({'name': 'Hub other company'})
        self.manager.company_ids = [Command.link(other.id)]
        foreign = self.env['res.partner'].create({'name': 'Other company customer',
            'ref': self.p1.ref, 'company_id': other.id})
        hub = self.p1.with_user(self.manager).with_company(self.company)
        self.assertNotIn(foreign.id, hub._sd_hub_members().ids)
        with self.assertRaises(AccessError):
            foreign.with_user(self.manager).with_company(self.company)._sd_hub_members()

    def test_order_messages_and_original_source(self):
        order = self.sale(self.p2, self.tights, confirmed=False)
        note = order.message_post(body='Quotation discussion', subtype_xmlid='mail.mt_note')
        hub = self.p1.with_user(self.manager)
        self.assertIn(note.id, hub.sd_history_ids.ids)
        action = note.with_user(self.manager).action_sd_open_source()
        self.assertEqual((action['res_model'], action['res_id']), ('sale.order', order.id))

    def test_employee_cannot_see_other_owner_crm_history(self):
        campaign = self.campaign()
        campaign.action_generate()
        entry = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        note = entry.message_post(body='Assigned employee only', subtype_xmlid='mail.mt_note')
        sources = self.p1.with_user(self.other_employee)._sd_hub_sources()
        self.assertNotIn(entry.id, sources['sansha.crm.opportunity'])
        self.assertNotIn(note.id, self.p1.with_user(self.other_employee).sd_history_ids.ids)
