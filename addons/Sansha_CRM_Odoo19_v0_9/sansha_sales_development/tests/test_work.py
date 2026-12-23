"""Native Odoo/PostgreSQL tests for workflow permissions and customer history."""
from datetime import timedelta
from odoo import fields, Command
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install', '-at_install', 'sansha_sales_development')
class TestWork(TestCampaign):
    def entry(self):
        campaign = self.campaign()
        campaign.action_generate()
        return campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')

    def test_employee_loads_purchase_overview_without_metadata_acl(self):
        entry = self.entry().with_user(self.employee)
        self.assertFalse(self.env['ir.model.fields'].with_user(self.employee).has_access('read'))
        self.assertTrue(entry.purchase_overview)
        entry.campaign_id._default_family_field()
        entry.campaign_id._default_report_field()
        self.assertIsInstance(entry.campaign_id.report_field_label, str)
        self.assertIsInstance(entry.campaign_id.purchase_family_field_label, str)
        self.env['sansha.crm.campaign'].with_user(self.employee).get_view(view_type='form')

    def test_all_dates_and_duplicate_order_history(self):
        old = self.sale(self.p2, self.other, dt='2024-01-15 12:00:00')
        quotation = self.sale(self.p1, self.other, confirmed=False, dt='2025-01-15 12:00:00')
        entry = self.entry()
        self.assertIn(old, entry.order_ids)
        self.assertIn(quotation, entry.order_ids)
        self.assertIn(old, entry.partner_id.action_sd_all_orders()['domain'] and entry._account_orders())
        self.assertEqual(entry.confirmed_order_count, 1)

    def test_log_contact_schedules_call_and_captures_author(self):
        entry = self.entry()
        day = fields.Date.context_today(entry) + timedelta(days=5)
        wizard = self.env['sansha.crm.contact.wizard'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'channel': 'call', 'outcome': 'interested',
            'note': 'Requested a call next week', 'next_date': day})
        wizard.action_save()
        contact = entry.contact_ids
        self.assertEqual(contact.author_id, self.employee)
        self.assertEqual(contact.next_contact_date, day)
        self.assertEqual(entry.stage, 'interested')
        self.assertEqual(entry.activity_ids.filtered('sd_managed').date_deadline, day)
        self.assertEqual(entry.activity_ids.filtered('sd_managed').activity_type_id, self.env.ref('mail.mail_activity_data_call'))

    def test_log_contact_with_completed_activity_keeps_history_immutable(self):
        entry = self.entry()
        activity = entry.activity_ids[:1]
        self.assertTrue(activity)
        wizard = self.env['sansha.crm.contact.wizard'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'note': 'Completed call',
            'complete_activity_ids': [Command.set(activity.ids)], 'schedule_next': False})
        wizard.action_save()
        contact = entry.contact_ids.with_user(self.employee)
        self.assertEqual(contact.completed_task_count, 1)
        self.assertEqual(contact.author_id, self.employee)
        # Odoo 19 archives completed activities to preserve their history.
        remaining = activity.exists()
        self.assertFalse(remaining.filtered("active"))
        if remaining:
            self.assertEqual(remaining.feedback, "Completed call")
        with self.assertRaises(AccessError):
            contact.write({'note': 'Rewrite history'})
        with self.assertRaises(AccessError):
            contact.with_user(self.other_employee)._record_completed_tasks(1)

    def test_cannot_complete_another_customers_activity(self):
        entry = self.entry()
        second = entry.campaign_id.opportunity_ids - entry
        self.assertTrue(second.activity_ids)
        wizard = self.env['sansha.crm.contact.wizard'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'note': 'Attempt', 'complete_activity_ids': [Command.set(second.activity_ids.ids)]})
        with self.assertRaises((AccessError, ValidationError)):
            wizard.action_save()

    def test_shared_contact_history_across_campaigns(self):
        entry = self.entry()
        self.env['sansha.crm.contact'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'outcome': 'other', 'note': 'Contacted today', 'channel': 'call'})
        another = self.entry()
        self.assertIn(entry.contact_ids, another.account_contacts)
        self.assertTrue(another.recent_contact_warning)

    def test_contact_author_cannot_be_forged_and_history_is_immutable(self):
        entry = self.entry()
        log = self.env['sansha.crm.contact'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'outcome': 'other', 'note': 'Called',
            'author_id': self.other_employee.id, 'contact_at': '2020-01-01 00:00:00'})
        self.assertEqual(log.author_id, self.employee)
        self.assertNotEqual(log.contact_at, fields.Datetime.to_datetime('2020-01-01 00:00:00'))
        with self.assertRaises(AccessError): log.write({'note': 'Changed'})
        with self.assertRaises(AccessError): log.unlink()

    def test_no_answer_is_not_successful_contact_for_order_attribution(self):
        entry = self.entry()
        self.env['sansha.crm.contact'].with_user(self.employee).create({
            'opportunity_id': entry.id, 'outcome': 'no_answer', 'note': 'No answer'})
        order = self.sale(self.p1, self.other, dt=fields.Datetime.now())
        with self.assertRaises(ValidationError):
            entry.write({'attribution': 'related', 'attributed_order_id': order.id, 'attribution_note': 'Cannot establish contact'})

    def test_new_order_after_contact_does_not_imply_attribution(self):
        entry = self.entry()
        self.env['sansha.crm.contact'].create({'opportunity_id': entry.id, 'outcome': 'interested', 'note': 'Discussed products'})
        order = self.sale(self.p2, self.other, dt=fields.Datetime.now() + timedelta(seconds=1))
        entry.invalidate_recordset()
        self.assertIn(order, entry.contact_order_ids)
        self.assertEqual(entry.attribution, 'unknown')
        entry.write({'attribution': 'related', 'attributed_order_id': order.id, 'attribution_note': 'Customer confirmed it followed our call'})
        self.assertEqual(entry.attribution, 'related')

    def test_discount_employee_cannot_approve_or_forge_state(self):
        entry = self.entry()
        vals = {'name': 'Proposal', 'opportunity_id': entry.id, 'percent': 10,
            'valid_until': fields.Date.context_today(entry)+timedelta(days=10), 'terms': 'One pair of the specified model'}
        discount = self.env['sansha.crm.discount'].with_user(self.employee).create(vals)
        with self.assertRaises(AccessError): discount.action_approve()
        with self.assertRaises(AccessError): discount.write({'state': 'approved'})
        discount.with_user(self.manager).action_approve()
        self.assertEqual(discount.approved_by, self.manager)
        with self.assertRaises(UserError): discount.write({'percent': 50})
        self.assertEqual(discount.percent, 10)

    def test_reassignment_moves_manual_and_managed_tasks(self):
        entry = self.entry()
        manual = entry.activity_schedule('mail.mail_activity_data_call', user_id=self.employee.id)
        promise = self.env['sansha.crm.commitment'].create({'name': 'Send samples', 'opportunity_id': entry.id})
        (entry.member_partner_ids | entry.partner_id).with_user(self.manager).write({'user_id': self.other_employee.id})
        self.assertEqual(manual.user_id, self.other_employee)
        self.assertEqual(promise.activity_ids.user_id, self.other_employee)
        self.assertEqual(entry.activity_ids.user_id, self.other_employee)

    def test_delete_campaign_removes_work_records_but_keeps_customer(self):
        entry = self.entry()
        log = self.env['sansha.crm.contact'].create({'opportunity_id': entry.id, 'outcome': 'other', 'note': 'Called'})
        promise = self.env['sansha.crm.commitment'].create({'name': 'Send samples', 'opportunity_id': entry.id})
        activity = promise.activity_ids
        partner = entry.partner_id
        entry.campaign_id.unlink()
        self.assertFalse(log.exists())
        self.assertFalse(promise.exists())
        self.assertFalse(activity.exists())
        self.assertTrue(partner.exists())

    def test_employee_cannot_open_team_overview(self):
        with self.assertRaises(AccessError):
            self.env['sansha.crm.dashboard'].with_user(self.employee).action_open_dashboard()

    def test_manager_overview_counts_recorded_author(self):
        entry = self.entry()
        self.env['sansha.crm.contact'].with_user(self.employee).create({'opportunity_id': entry.id, 'outcome': 'other', 'note': 'Called'})
        action = self.env['sansha.crm.dashboard'].with_user(self.manager).action_open_dashboard()
        rows = self.env['sansha.crm.dashboard'].with_user(self.manager).search(action['domain'])
        row = rows.filtered(lambda r: r.employee_id == self.employee)
        self.assertEqual(row.contacts_week, 1)
        self.assertEqual(row.customers_week, 1)

    def test_work_queue_search_with_odoo_normalized_domains(self):
        from odoo.tools import OrderedSet
        entry = self.entry()
        entry.write({'next_action_date': fields.Date.context_today(entry)})
        model = self.env['sansha.crm.opportunity'].with_user(self.manager)
        self.assertIn(entry, model.search([('work_status', '=', 'today')]))
        self.assertIn(entry, model.search([('work_status', 'in', OrderedSet(['today', 'overdue']))]))
        self.assertNotIn(entry, model.search([('work_status', 'not in', OrderedSet(['today']))]))
        self.assertFalse(model.search([('work_status', 'in', OrderedSet())]))

    def test_priority_search_with_odoo_normalized_domains(self):
        from odoo.tools import OrderedSet
        entry = self.entry()
        model = self.env['sansha.crm.opportunity'].with_user(self.manager)
        score = entry.priority
        self.assertIn(entry, model.search([('priority', '=', score)]))
        self.assertIn(entry, model.search([('priority', 'in', OrderedSet([score]))]))
        self.assertNotIn(entry, model.search([('priority', '!=', score)]))
        self.assertFalse(model.search([('priority', 'in', OrderedSet())]))
        self.assertIn(entry, model.search([('priority', '>=', score)]))

    def test_account_summary_accepts_false_category_display_name(self):
        from unittest.mock import patch
        self.sale(self.p1,self.other)
        category=self.env['product.category'].create({'name':'Known additional category'})
        extra=self.env['product.product'].create({'name':'Known additional product','type':'consu','categ_id':category.id,'list_price':10})
        self.sale(self.p1,extra)
        entry=self.entry()
        self.assertTrue(entry)
        model=type(self.env['product.category'])
        original=model._compute_display_name
        category_id=self.other_cat.id
        def compute_names(records):
            original(records)
            for record in records:
                if record.id==category_id:
                    record.display_name=False
        try:
            with patch.object(model,'_compute_display_name',compute_names):
                self.env['product.category'].invalidate_model(['display_name'])
                entry.invalidate_recordset()
                html=entry.purchase_overview
                self.assertIn('Unclassified category',html)
        finally:
            self.env['product.category'].invalidate_model(['display_name'])

    def test_purchase_summary_keeps_html_escaping(self):
        from markupsafe import Markup
        from ..work_core import purchase_breakdown
        row=purchase_breakdown([{'category_id':1,'category_label':'<script>bad</script>',
            'uom_id':1,'uom_label':'<b>unit</b>','quantity':1}])[0]
        html=str(Markup('<li>{}: {} {}</li>').format(*row))
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
