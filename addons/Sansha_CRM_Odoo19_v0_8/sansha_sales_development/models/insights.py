from collections import defaultdict
from datetime import timedelta
from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from ..sales_core import cadence_health, recommend_categories
from .report_category import report_value
from .work import followup_access
from .opportunity import TERMINAL


class OpportunityInsights(models.Model):
    _inherit = 'sansha.crm.opportunity'

    health_state = fields.Selection([('insufficient','Not enough history'),('healthy','Within normal cycle'),
        ('watch','Order expected'),('risk','Overdue for normal buying cycle')], compute='_compute_health', search='_search_health')
    normal_order_interval = fields.Integer(compute='_compute_health', string='Normal Interval (Days)')
    days_since_order = fields.Integer(compute='_compute_health')
    expected_order_date = fields.Date(compute='_compute_health')
    health_explanation = fields.Char(compute='_compute_health')
    recommendation_html = fields.Html(compute='_compute_recommendations')
    recommendation_peer_count = fields.Integer(compute='_compute_recommendations')
    person_ids = fields.One2many('sansha.crm.person','opportunity_id')
    offer_ids = fields.One2many('sansha.crm.offer','opportunity_id')
    sample_ids = fields.One2many('sansha.crm.sample','opportunity_id')
    interview_ids = fields.One2many('sansha.crm.interview','opportunity_id')
    all_person_ids = fields.Many2many('sansha.crm.person',compute='_compute_account_items')
    all_offer_ids = fields.Many2many('sansha.crm.offer',compute='_compute_account_items')
    all_sample_ids = fields.Many2many('sansha.crm.sample',compute='_compute_account_items')
    primary_person_id = fields.Many2one('sansha.crm.person', string='Primary Contact Person')

    @api.depends('order_ids', 'order_ids.date_order', 'order_ids.state')
    def _compute_health(self):
        for rec in self:
            dates = [fields.Date.context_today(rec,timestamp=o.date_order) for o in rec.order_ids if o.state in ('sale','done')]
            result = cadence_health(dates, fields.Date.context_today(rec))
            rec.health_state, rec.normal_order_interval = result['state'], result['interval']
            rec.days_since_order, rec.expected_order_date = result['elapsed'], result['expected']
            rec.health_explanation = result['reason']

    @api.model
    def _search_health(self, operator, value):
        from ..work_core import matches_search
        if operator not in ('=','!=','in','not in'):
            raise UserError(_('Unsupported account health filter.'))
        return [('id','in',self.search([]).filtered(lambda r: matches_search(r.health_state,operator,value)).ids)]

    def _compute_account_items(self):
        for rec in self:
            domain = [('company_id','=',rec.company_id.id),('account_key','=',rec.account_key)]
            rec.all_person_ids = self.env['sansha.crm.person'].search(domain)
            rec.all_offer_ids = self.env['sansha.crm.offer'].search(domain)
            rec.all_sample_ids = self.env['sansha.crm.sample'].search(domain)

    @api.constrains('primary_person_id')
    def _check_primary_person(self):
        for rec in self:
            person = rec.primary_person_id
            if person and (person.company_id != rec.company_id or person.account_key != rec.account_key):
                raise UserError(_('The contact person must belong to this customer code and company.'))

    def _compute_recommendations(self):
        # Never sudo purchases. Recommendations use only orders the viewer may read.
        cache = {}
        for rec in self:
            config = (rec.company_id.id,rec.campaign_id.category_source,rec.campaign_id.report_field_id.id)
            if config not in cache:
                domain = [('company_id','=',rec.company_id.id),('state','in',['sale','done']),
                          ('date_order','>=',fields.Datetime.now()-timedelta(days=365)),('date_order','<=',fields.Datetime.now())]
                orders = self.env['sale.order'].search(domain)
                accounts, labels = {}, {}
                for order in orders:
                    partner = order.partner_id.commercial_partner_id
                    key = 'code:'+partner.ref.strip().upper() if partner.ref and partner.ref.strip() else 'partner:'+str(partner.id)
                    entry = accounts.setdefault(key,{'partners':self.env['res.partner'],'categories':set()})
                    entry['partners'] |= partner
                    for line in order.order_line.filtered(lambda l: not l.display_type and not l.is_downpayment and l.product_uom_qty > 0):
                        if rec.campaign_id.category_source == 'report':
                            field = rec.campaign_id.report_field_id
                            if not field: continue
                            cat, label = report_value(line.product_id,field)
                        else:
                            cat, label = str(line.product_id.categ_id.id), line.product_id.categ_id.display_name
                        if cat:
                            entry['categories'].add(cat)
                            labels[cat] = label
                for entry in accounts.values():
                    candidates = entry['partners'].filtered('active') or entry['partners']
                    canonical = candidates.sorted('id')[:1]
                    entry['cohort'] = (canonical.country_id.id, canonical.sd_customer_type_id.id)
                cache[config] = accounts, labels
            accounts, labels = cache[config]
            cohort = (rec.country_id.id,rec.customer_type_id.id)
            if not all(cohort):
                rec.recommendation_peer_count = 0
                rec.recommendation_html = '<p>Set the customer country and customer type before comparing peers.</p>'
                continue
            peers = [entry['categories'] for key,entry in accounts.items() if key != rec.account_key and entry['cohort'] == cohort]
            owned = set()
            for line in rec.order_ids.filtered(lambda o:o.state in ('sale','done')).order_line.filtered(lambda l:not l.display_type and not l.is_downpayment and l.product_uom_qty>0):
                if rec.campaign_id.category_source == 'report':
                    if not rec.campaign_id.report_field_id: continue
                    cat,_label = report_value(line.product_id,rec.campaign_id.report_field_id)
                else: cat = str(line.product_id.categ_id.id)
                if cat: owned.add(cat)
            suggested = recommend_categories(peers,owned)
            rec.recommendation_peer_count = len(peers)
            if len(peers) < 5:
                rec.recommendation_html = Markup('<p>Not enough comparable customers: {}. At least 5 other customer codes of the same country and type are required.</p>').format(len(peers))
            elif not suggested:
                rec.recommendation_html = '<p>No unpurchased category meets the recommendation threshold.</p>'
            else:
                rows = [Markup('<li><b>{}</b>: {} of {} comparable customers ({}%).</li>').format(labels.get(cat,cat),count,total,round(100*count/total)) for cat,count,total in suggested]
                rec.recommendation_html = Markup('<ul>{}</ul><p>Peers: confirmed orders in the last 365 days. Already purchased categories use all dates. Minimum 3 peers and 40% support; no individual peer identities are shown. Existing Sales permissions apply. This is a statistical suggestion, not a purchase forecast.</p>').format(Markup('').join(rows))

    def _action_new_account_item(self,model,label):
        self.ensure_one()
        followup_access(self)
        return {'type':'ir.actions.act_window','name':label,'res_model':model,'view_mode':'form','target':'new',
                'context':{'default_opportunity_id':self.id}}

    def action_add_person(self):
        return self._action_new_account_item('sansha.crm.person',_('Add Organization Contact'))

    def action_add_offer(self):
        return self._action_new_account_item('sansha.crm.offer',_('Track Proposal'))

    def action_add_sample(self):
        return self._action_new_account_item('sansha.crm.sample',_('Track Sample'))

    def action_start_playbook(self):
        return self._action_new_account_item('sansha.crm.interview',_('Start Conversation Playbook'))

    def action_create_health_task(self):
        for rec in self:
            followup_access(rec)
            if rec.health_state not in ('risk','watch'):
                continue
            if rec.campaign_id.state == 'closed' or not rec.eligible or rec.purchase_detected or rec.stage in TERMINAL:
                continue
            if not rec.user_id:
                raise UserError(_('Assign this customer before creating a reminder.'))
            # Keep existing open tasks; never create a second reminder for the same follow-up.
            if not rec.activity_ids:
                rec.write({'next_action_date':fields.Date.context_today(rec)})
        return True

    def unlink(self):
        for model in ('sansha.crm.person','sansha.crm.offer','sansha.crm.sample','sansha.crm.interview'):
            self.env[model].search([('opportunity_id','in',self.ids)]).unlink()
        return super().unlink()


class CampaignSalesTools(models.Model):
    _inherit = 'sansha.crm.campaign'

    def action_refresh_sales_tools(self):
        self._manager()
        records=self.opportunity_ids
        records.filtered(lambda r:r.user_id and r.user_id.active and r.user_id.has_group('sansha_sales_development.group_user')).action_create_health_task()
        self.env['sansha.crm.offer'].search([('opportunity_id','in',records.ids)])._refresh_linked_order()
        self.env['sansha.crm.sample'].search([('opportunity_id','in',records.ids)])._refresh_delivery()
        return True

    @api.model
    def _cron_work_refresh(self):
        super()._cron_work_refresh()
        if self.env.user.has_group('sansha_sales_development.group_manager'):
            self.search([('state','=','running')]).action_refresh_sales_tools()

    def action_close(self):
        result=super().action_close()
        records=self.opportunity_ids
        for model in ('sansha.crm.offer','sansha.crm.sample','sansha.crm.person','sansha.crm.interview','sansha.crm.commitment'):
            self.env[model].search([('opportunity_id','in',records.ids)]).activity_ids.unlink()
        return result


class ManagerInsights(models.TransientModel):
    _inherit = 'sansha.crm.dashboard'
    at_risk_codes = fields.Integer(string='Buying Cycle Overdue Codes',readonly=True)
    waiting_proposals = fields.Integer(readonly=True)
    samples_feedback_due = fields.Integer(readonly=True)

    @api.model
    def action_open_dashboard(self):
        action=super().action_open_dashboard()
        for row in self.search(action['domain']):
            base=[('company_id','in',(row.company_ids & self.env.companies).ids),('user_id','=',row.employee_id.id or False)]
            own=self.env['sansha.crm.opportunity'].search(base+[('campaign_id.state','!=','closed'),('eligible','=',True),('purchase_detected','=',False)])
            risk=own.filtered(lambda r:r.health_state=='risk')
            offers=self.env['sansha.crm.offer'].search_count(base+[('state','=','waiting'),('opportunity_id.campaign_id.state','!=','closed')])
            samples=self.env['sansha.crm.sample'].search_count(base+[('state','in',['sent','delivered']),
                ('feedback_due','<=',fields.Date.context_today(self)),('opportunity_id.campaign_id.state','!=','closed')])
            row.write({'at_risk_codes':len({(r.company_id.id,r.account_key) for r in risk}),
                       'waiting_proposals':offers,'samples_feedback_due':samples})
        return action

    def action_health_risk(self):
        return self._open_followups([('health_state','=','risk'),('campaign_id.state','!=','closed'),
                                    ('eligible','=',True),('purchase_detected','=',False)])
