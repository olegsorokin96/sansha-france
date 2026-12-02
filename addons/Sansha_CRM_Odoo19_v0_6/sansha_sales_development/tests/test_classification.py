"""Native classification selection tests for Odoo 19/PostgreSQL."""
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install','-at_install','sansha_sales_development')
class TestClassification(TestCampaign):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        model=cls.env['ir.model']._get_id('product.product')
        cls.family_field=cls.env['ir.model.fields'].create({'name':'x_sd_test_family','field_description':'SD Family',
            'model_id':model,'ttype':'char','state':'manual','store':True})
        cls.minor_field=cls.env['ir.model.fields'].create({'name':'x_sd_test_minor','field_description':'SD Minor Category',
            'model_id':model,'ttype':'char','state':'manual','store':True})
        cls.tights.write({'x_sd_test_family':'Duval','x_sd_test_minor':'Competition'})
        cls.other.write({'x_sd_test_family':'Other Family','x_sd_test_minor':'Other Minor'})

    def test_create_autoloads_family_values(self):
        campaign=self.campaign(category_source='report',report_field_id=self.family_field.id,category_ids=[Command.clear()])
        values=self.env['sansha.report.category'].search([('source_field_id','=',self.family_field.id)])
        self.assertIn('Duval',values.mapped('name'))
        self.assertFalse(campaign.report_category_ids)

    def test_onchange_loads_minor_and_clears_family_selection(self):
        campaign=self.campaign(category_source='report',report_field_id=self.family_field.id,category_ids=[Command.clear()])
        family=self.env['sansha.report.category'].search([('source_field_id','=',self.family_field.id)],limit=1)
        pseudo=self.env['sansha.crm.campaign'].with_user(self.manager).new({
            'report_field_id':self.minor_field.id,'report_category_ids':[Command.set(family.ids)],'category_source':'report'})
        pseudo._onchange_classification()
        self.assertFalse(pseudo.report_category_ids)
        self.assertTrue(self.env['sansha.report.category'].search([('source_field_id','=',self.minor_field.id)]))

    def test_persisted_field_switch_clears_stale_categories(self):
        campaign=self.campaign(category_source='report',report_field_id=self.family_field.id,category_ids=[Command.clear()])
        family=self.env['sansha.report.category'].search([('source_field_id','=',self.family_field.id)],limit=1)
        campaign.report_category_ids=[Command.set(family.ids)]
        campaign.write({'report_field_id':self.minor_field.id})
        self.assertFalse(campaign.report_category_ids)
        self.assertTrue(self.env['sansha.report.category'].search([('source_field_id','=',self.minor_field.id)]))

    def test_family_campaign_checks_family_purchases(self):
        self.sale(self.p2,self.tights)
        campaign=self.campaign(category_source='report',report_field_id=self.family_field.id,category_ids=[Command.clear()])
        category=self.env['sansha.report.category'].search([('source_field_id','=',self.family_field.id),('name','=','Duval')])
        campaign.report_category_ids=[Command.set(category.ids)]
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001'))
        with self.assertRaises(UserError):campaign.write({'report_field_id':self.minor_field.id})

    def test_minor_campaign_checks_minor_purchases(self):
        self.sale(self.p2,self.tights)
        campaign=self.campaign(category_source='report',report_field_id=self.minor_field.id,category_ids=[Command.clear()])
        category=self.env['sansha.report.category'].search([('source_field_id','=',self.minor_field.id),('name','=','Competition')])
        campaign.report_category_ids=[Command.set(category.ids)]
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001'))

    def test_blank_family_does_not_exclude_even_with_legacy_flag(self):
        self.other.write({'x_sd_test_family':False})
        self.sale(self.p2,self.other)
        campaign=self.campaign(category_source='report',report_field_id=self.family_field.id,
            category_ids=[Command.clear()],exclude_unclassified=True,activity_scope='active')
        category=self.env['sansha.report.category'].search([('source_field_id','=',self.family_field.id),('name','=','Duval')])
        campaign.report_category_ids=[Command.set(category.ids)]
        campaign.action_generate()
        self.assertTrue(campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001'))

    def test_blank_minor_does_not_hide_known_selected_purchase(self):
        self.other.write({'x_sd_test_minor':False})
        self.sale(self.p1,self.other)
        self.sale(self.p2,self.tights)
        campaign=self.campaign(category_source='report',report_field_id=self.minor_field.id,
            category_ids=[Command.clear()],exclude_unclassified=True,activity_scope='active')
        category=self.env['sansha.report.category'].search([('source_field_id','=',self.minor_field.id),('name','=','Competition')])
        campaign.report_category_ids=[Command.set(category.ids)]
        campaign.action_generate()
        self.assertFalse(campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001'))

    def test_purchase_summary_groups_family_across_products(self):
        self.other.write({'x_sd_test_family':'JB9C'})
        second=self.env['product.product'].create({'name':'Another size','type':'consu',
            'categ_id':self.other_cat.id,'x_sd_test_family':'JB9C'})
        first=self.sale(self.p1,self.other)
        first.order_line.product_uom_qty=2
        other=self.sale(self.p2,second)
        other.order_line.product_uom_qty=6
        campaign=self.campaign(purchase_family_field_id=self.family_field.id)
        campaign.action_generate()
        entry=campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001')
        overview=str(entry._build_purchase_overview(first|other))
        self.assertIn('JB9C',overview)
        self.assertIn('>8.0<',overview)
        self.assertIn('Purchased Models',overview)
