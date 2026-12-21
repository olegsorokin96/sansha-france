from datetime import timedelta
from collections import Counter
from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import AccessError
from .opportunity import MANAGER, TERMINAL


class Dashboard(models.TransientModel):
    _name = 'sansha.crm.dashboard'
    _description = 'Manager Work Overview Snapshot'
    _order = 'overdue desc, name'

    name = fields.Char(readonly=True)
    employee_id = fields.Many2one('res.users', readonly=True)
    company_ids = fields.Many2many('res.company', readonly=True)
    generated_at = fields.Datetime(readonly=True)
    customer_count = fields.Integer(string='Customer Codes', readonly=True)
    followup_count = fields.Integer(string='Open Follow-ups', readonly=True)
    overdue = fields.Integer(readonly=True)
    today = fields.Integer(readonly=True)
    week = fields.Integer(string='Next 7 Days', readonly=True)
    missing = fields.Integer(string='No Next Action', readonly=True)
    completed_tasks_week = fields.Integer(string='Tasks Completed / 7 Days', readonly=True)
    contacts_week = fields.Integer(string='Contacts / 7 Days', readonly=True)
    customers_week = fields.Integer(string='Contacted Codes / 7 Days', readonly=True)
    new_orders = fields.Integer(string='Detected Orders', readonly=True)
    related_orders = fields.Integer(string='Confirmed Related Orders', readonly=True)
    overdue_promises = fields.Integer(string='Overdue Commitments', readonly=True)
    pending_discounts = fields.Integer(string='Pending Discounts', readonly=True)
    weekly_summary = fields.Html(readonly=True)

    @api.model
    def action_open_dashboard(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('The team overview is for CRM managers.'))
        Opportunity = self.env['sansha.crm.opportunity']
        records = Opportunity.search([])
        start = fields.Datetime.now() - timedelta(days=7)
        contacts = self.env['sansha.crm.contact'].search([('contact_at', '>=', start)])
        employees = records.user_id | contacts.author_id
        rows = []
        for employee in list(employees) + [self.env['res.users']]:
            own = records.filtered(lambda r: r.user_id == employee)
            opened = own.filtered(lambda r: r.campaign_id.state != 'closed' and r.eligible and not r.purchase_detected and r.stage not in TERMINAL)
            calls = contacts.filtered(lambda c: c.author_id == employee)
            outcomes = Counter(dict(c._fields['outcome'].selection)[c.outcome] for c in calls)
            reasons = Counter(dict(c._fields['refusal_reason'].selection)[c.refusal_reason] for c in calls if c.refusal_reason)
            commitments = self.env['sansha.crm.commitment'].search([
                ('user_id', '=', employee.id or False), ('state', '=', 'open'),
                ('opportunity_id.campaign_id.state', '!=', 'closed'), ('due_date', '<', fields.Date.context_today(self))])
            pending = self.env['sansha.crm.discount'].search_count([('user_id', '=', employee.id or False), ('state', '=', 'pending')])
            rows.append({'name': employee.display_name or _('Unassigned'), 'employee_id': employee.id or False,
                'company_ids': [(6, 0, self.env.companies.ids)], 'generated_at': fields.Datetime.now(),
                'customer_count': len({(r.company_id.id, r.account_key) for r in opened}), 'followup_count': len(opened),
                'overdue': len(opened.filtered(lambda r: r.work_status == 'overdue')),
                'today': len(opened.filtered(lambda r: r.work_status == 'today')),
                'week': len(opened.filtered(lambda r: r.work_status == 'week')),
                'missing': len(opened.filtered(lambda r: r.work_status == 'missing')),
                'completed_tasks_week': sum(calls.mapped('completed_task_count')), 'contacts_week': len(calls), 'customers_week': len({(c.company_id.id, c.opportunity_id.account_key) for c in calls}),
                'new_orders': len(own.contact_order_ids),
                'related_orders': len(own.filtered(lambda r: r.attribution == 'related').attributed_order_id),
                'overdue_promises': len(commitments), 'pending_discounts': pending,
                'weekly_summary': Markup('<h3>Recorded contacts in the last 7 days</h3><p>{}</p><h4>Reasons for declining</h4><p>{}</p><p>Counts use structured Log Contact entries and manually marked sent emails. Notes alone do not count as contacts. Completed task counts cover tasks completed through Log Contact; other manual activity completions remain in the customer chatter. Task and order counts are current snapshots. Detected orders are confirmed orders since the first recorded successful contact in each campaign, across all categories. They do not establish attribution.</p>').format(
                    '; '.join('%s: %s' % item for item in sorted(outcomes.items())) or _('No recorded contacts'),
                    '; '.join('%s: %s' % item for item in sorted(reasons.items())) or _('No recorded reasons'))})
        created = self.create(rows)
        return {'type': 'ir.actions.act_window', 'name': _('Manager Overview — refresh to update'),
            'res_model': self._name, 'view_mode': 'list,form', 'domain': [('id', 'in', created.ids)], 'context': {}}

    def action_refresh(self):
        return self.action_open_dashboard()

    def _open_followups(self, extra=None):
        self.ensure_one()
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('The team overview is for CRM managers.'))
        return {'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'sansha.crm.opportunity',
            'view_mode': 'list,kanban,form,pivot', 'domain': [('company_id', 'in', (self.company_ids & self.env.companies).ids),
            ('user_id', '=', self.employee_id.id or False)] + (extra or []), 'context': {}}

    def action_all(self):
        return self._open_followups([('campaign_id.state', '!=', 'closed')])

    def action_overdue(self):
        return self._open_followups([('work_status', '=', 'overdue')])

    def action_today(self):
        return self._open_followups([('work_status', '=', 'today')])

    def action_missing(self):
        return self._open_followups([('work_status', '=', 'missing')])

    def action_orders(self):
        return self._open_followups([('id', 'in', self.env['sansha.crm.opportunity'].search([('user_id', '=', self.employee_id.id or False)]).filtered('contact_order_count').ids)])

    def action_commitments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Employee Commitments'), 'res_model': 'sansha.crm.commitment',
            'view_mode': 'list,form', 'domain': [('user_id', '=', self.employee_id.id or False), ('state', '=', 'open')], 'context': {}}
