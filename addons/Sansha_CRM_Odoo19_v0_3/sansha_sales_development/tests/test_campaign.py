"""Integration suite. Must be run on Odoo 19 with PostgreSQL; not a mock of the ORM."""
from datetime import datetime
from odoo import Command
from odoo.tests.common import TransactionCase
from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError


@tagged('post_install', '-at_install', 'sansha_sales_development')
class TestCampaign(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        manager_group = cls.env.ref('sansha_sales_development.group_manager')
        employee_group = cls.env.ref('sansha_sales_development.group_user')
        cls.manager = cls.env['res.users'].create({'name': 'SD test manager', 'login': 'sd-test-manager',
            'company_id': cls.company.id, 'company_ids': [Command.set([cls.company.id])],
            'group_ids': [Command.set([manager_group.id])]})
        cls.employee = cls.env['res.users'].create({'name': 'SD test employee', 'login': 'sd-test-employee',
            'company_id': cls.company.id, 'company_ids': [Command.set([cls.company.id])],
            'group_ids': [Command.set([employee_group.id])]})
        cls.other_employee = cls.env['res.users'].create({'name': 'SD other employee', 'login': 'sd-other-employee',
            'company_id': cls.company.id, 'company_ids': [Command.set([cls.company.id])],
            'group_ids': [Command.set([employee_group.id])]})
        cls.root = cls.env['product.category'].create({'name': 'SD tights'})
        cls.child = cls.env['product.category'].create({'name': 'SD child', 'parent_id': cls.root.id})
        cls.other_cat = cls.env['product.category'].create({'name': 'SD other'})
        cls.tights = cls.env['product.product'].create({'name': 'SD tights product', 'type': 'consu', 'categ_id': cls.child.id, 'list_price': 10})
        cls.other = cls.env['product.product'].create({'name': 'SD other product', 'type': 'consu', 'categ_id': cls.other_cat.id, 'list_price': 10})
        cls.p1 = cls.env['res.partner'].create({'name': 'SD customer 1', 'ref': 'W-SD-001', 'email': 'one@example.invalid', 'user_id': cls.employee.id})
        cls.p2 = cls.env['res.partner'].create({'name': 'SD duplicate', 'ref': ' w-sd-001 ', 'email': 'two@example.invalid', 'user_id': cls.employee.id})
        cls.p3 = cls.env['res.partner'].create({'name': 'SD school', 'ref': 'S-SD-002', 'email': 'school@example.invalid', 'user_id': cls.employee.id})

    def campaign(self, **kw):
        vals = {'name': 'SD test campaign', 'company_id': self.company.id, 'category_source': 'standard',
            'category_ids': [Command.set([self.root.id])], 'date_from': '2026-01-01', 'date_to': '2026-12-31',
            'timezone': 'UTC', 'customer_ids': [Command.set([self.p1.id, self.p3.id])], 'activity_scope': 'all'}
        vals.update(kw)
        return self.env['sansha.crm.campaign'].with_user(self.manager).create(vals)

    def sale(self, partner, product, confirmed=True, dt='2026-06-15 12:00:00'):
        order = self.env['sale.order'].create({'partner_id': partner.id, 'company_id': self.company.id,
            'order_line': [Command.create({'product_id': product.id, 'name': product.name, 'product_uom_qty': 1, 'price_unit': 10})]})
        if confirmed:
            order.action_confirm()
        order.write({'date_order': dt})
        return order

    def test_duplicate_codes_share_purchase_history(self):
        self.sale(self.p2, self.tights)
        self.sale(self.p1, self.other)
        campaign = self.campaign()
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_duplicates_generate_one_followup(self):
        campaign = self.campaign()
        campaign.action_generate()
        records = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        self.assertEqual(len(records), 1)
        self.assertEqual(set(records.member_partner_ids.ids), {self.p1.id, self.p2.id})

    def test_repeated_generation_preserves_notes_and_activity(self):
        campaign = self.campaign()
        campaign.action_generate()
        entry = campaign.opportunity_ids[0]
        entry.write({'note': 'Keep this note', 'stage': 'interested'})
        count, activity_count = len(campaign.opportunity_ids), len(entry.activity_ids)
        campaign.action_generate()
        self.assertEqual(len(campaign.opportunity_ids), count)
        self.assertEqual(entry.note, 'Keep this note')
        self.assertEqual(entry.stage, 'interested')
        self.assertEqual(len(entry.activity_ids), activity_count)

    def test_quotation_is_not_purchase(self):
        self.sale(self.p1, self.tights, confirmed=False)
        campaign = self.campaign()
        campaign.action_generate()
        self.assertTrue(campaign.opportunity_ids.filtered(lambda r: r.partner_id == self.p1))

    def test_delivery_contact_rolls_up(self):
        contact = self.env['res.partner'].create({'name': 'SD contact', 'parent_id': self.p2.id})
        self.sale(contact, self.tights)
        campaign = self.campaign()
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_archived_duplicate_history_is_included(self):
        self.sale(self.p2, self.tights)
        self.p2.active = False
        campaign = self.campaign()
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_owner_transfer_changes_all_duplicates(self):
        campaign = self.campaign()
        campaign.action_generate()
        entry = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        wizard = self.env['sansha.crm.assignment'].with_user(self.manager).create({
            'opportunity_ids': [Command.set(entry.ids)], 'user_id': self.other_employee.id, 'confirmed': True})
        wizard.action_apply()
        self.assertEqual(self.p1.user_id, self.other_employee)
        self.assertEqual(self.p2.user_id, self.other_employee)
        self.assertEqual(entry.user_id, self.other_employee)
        self.assertFalse(entry.with_user(self.employee).search([('id', '=', entry.id)]))

    def test_employee_cannot_generate_or_transfer(self):
        campaign = self.campaign()
        campaign.action_generate()
        with self.assertRaises(AccessError):
            campaign.with_user(self.employee).action_generate()
        with self.assertRaises(AccessError):
            campaign.opportunity_ids[:1].with_user(self.employee).action_assign()
        with self.assertRaises(AccessError):
            campaign.opportunity_ids[:1].with_user(self.employee).write({'eligible': False})

    def test_campaigns_have_independent_states(self):
        one, two = self.campaign(), self.campaign(name='SD second campaign')
        one.action_generate()
        two.action_generate()
        one.opportunity_ids[:1].write({'stage': 'interested'})
        self.assertTrue(all(r.stage == 'review' for r in two.opportunity_ids))

    def test_generated_settings_are_frozen(self):
        campaign = self.campaign()
        campaign.action_generate()
        with self.assertRaises(UserError):
            campaign.write({'date_to': '2026-11-30'})
        copied = campaign.copy({'name': 'New period'})
        self.assertFalse(copied.generated_at)
        self.assertFalse(copied.opportunity_ids)
        self.assertEqual(copied.state, 'draft')

    def test_report_field_uses_case_normalisation(self):
        self.tights.default_code = 'Tights'
        self.other.default_code = 'tights'
        field = self.env['ir.model.fields'].search([('model', '=', 'product.product'), ('name', '=', 'default_code')], limit=1)
        campaign = self.campaign(category_source='report', category_ids=[Command.clear()], report_field_id=field.id)
        campaign.action_load_report_categories()
        report_category = self.env['sansha.report.category'].search([('source_field_id', '=', field.id), ('key', '=', 'text:tights')])
        self.assertEqual(len(report_category), 1)
        campaign.write({'report_category_ids': [Command.set(report_category.ids)]})
        self.sale(self.p2, self.other)
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_missing_one_category_mode(self):
        self.sale(self.p2, self.tights)
        campaign = self.campaign(category_ids=[Command.set([self.root.id, self.other_cat.id])], selection_mode='missing')
        campaign.action_generate()
        record = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        self.assertEqual(record.missing_category_ids, self.other_cat)

    def test_conflicting_salespeople_require_resolution(self):
        self.p2.user_id = self.other_employee
        campaign = self.campaign()
        campaign.action_generate()
        record = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        self.assertTrue(record.owner_conflict)
        with self.assertRaises(UserError):
            record.action_download_email()

    def test_end_date_is_inclusive(self):
        self.sale(self.p2, self.tights, dt='2026-11-30 23:59:59')
        campaign = self.campaign(date_to='2026-11-30')
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_next_day_is_outside_period(self):
        self.sale(self.p2, self.tights, dt='2026-12-01 00:00:00')
        campaign = self.campaign(date_to='2026-11-30')
        campaign.action_generate()
        self.assertTrue(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_no_order_campaign_needs_no_category_or_report_field(self):
        campaign = self.campaign(activity_scope='inactive', category_source='report', report_field_id=False,
                                 report_category_ids=[Command.clear()], category_ids=[Command.clear()])
        campaign.action_generate()
        entry = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        self.assertEqual(len(entry), 1)
        self.assertFalse(entry.missing_category_ids)
        self.assertFalse(entry.missing_report_category_ids)
        self.assertNotIn('{categories}', entry.body)
        self.assertIn('catalogue', entry.body)

    def test_no_order_campaign_excludes_purchase_on_any_duplicate(self):
        self.sale(self.p2, self.other)
        campaign = self.campaign(activity_scope='inactive', category_ids=[Command.clear()], report_field_id=False)
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_no_order_campaign_ignores_quotations(self):
        self.sale(self.p2, self.other, confirmed=False)
        campaign = self.campaign(activity_scope='inactive', category_ids=[Command.clear()], report_field_id=False)
        campaign.action_generate()
        self.assertTrue(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_no_order_campaign_counts_even_empty_confirmed_order(self):
        # Imported/legacy databases can contain confirmed orders without qualifying product lines.
        order = self.env['sale.order'].create({'partner_id': self.p2.id, 'company_id': self.company.id})
        order.write({'state': 'sale', 'date_order': '2026-06-15 12:00:00'})
        campaign = self.campaign(activity_scope='inactive', category_ids=[Command.clear()], report_field_id=False)
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001'))

    def test_no_order_new_purchase_detection_is_category_independent(self):
        campaign = self.campaign(activity_scope='inactive', category_ids=[Command.clear()], report_field_id=False)
        campaign.action_generate()
        entry = campaign.opportunity_ids.filtered(lambda r: r.account_key == 'code:W-SD-001')
        from odoo import fields
        self.sale(self.p2, self.other, dt=fields.Datetime.now())
        campaign.action_check_purchases()
        self.assertTrue(entry.purchase_detected)
        self.assertTrue(entry.detected_order_id)

    def test_no_order_templates_backfill_on_old_campaign(self):
        campaign = self.campaign(activity_scope='inactive', category_ids=[Command.clear()], report_field_id=False)
        campaign.template_ids.write({'inactive_subject': False, 'inactive_body': False})
        campaign.action_generate()
        self.assertTrue(all(t.inactive_subject and t.inactive_body for t in campaign.template_ids))

    def test_manager_delete_campaign_cleans_followups_only(self):
        order = self.sale(self.p1, self.other)
        campaign = self.campaign()
        campaign.action_generate()
        entries = campaign.opportunity_ids
        activities = entries.activity_ids
        attachment = self.env['ir.attachment'].create({
            'name': 'draft.eml', 'type': 'binary', 'datas': 'dGVzdA==',
            'res_model': entries._name, 'res_id': entries[0].id})
        campaign.unlink()
        self.assertFalse(campaign.exists())
        self.assertFalse(entries.exists())
        self.assertFalse(activities.exists())
        self.assertFalse(attachment.exists())
        self.assertTrue(order.exists())
        self.assertTrue(self.p1.exists())
        self.assertTrue(self.p2.exists())

    def test_employee_cannot_delete_campaign_or_followup(self):
        campaign = self.campaign()
        campaign.action_generate()
        entry = campaign.opportunity_ids.filtered(lambda r: r.user_id == self.employee)[:1]
        self.assertTrue(entry)
        with self.assertRaises(AccessError):
            campaign.with_user(self.employee).unlink()
        with self.assertRaises(AccessError):
            entry.with_user(self.employee).unlink()

    def test_manager_can_delete_individual_followup(self):
        campaign = self.campaign()
        campaign.action_generate()
        entry = campaign.opportunity_ids[:1]
        partner = entry.partner_id
        entry.unlink()
        self.assertFalse(entry.exists())
        self.assertTrue(campaign.exists())
        self.assertTrue(partner.exists())

    def test_closed_campaign_keeps_history_accessible(self):
        campaign = self.campaign()
        campaign.action_generate()
        entries = campaign.opportunity_ids
        campaign.action_close()
        self.assertTrue(entries.exists())
        self.assertEqual(campaign.action_opportunities()['context']['search_default_eligible'], 0)
