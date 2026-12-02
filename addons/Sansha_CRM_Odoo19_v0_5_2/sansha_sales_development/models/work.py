from datetime import timedelta
from markupsafe import Markup
from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from ..work_core import queue_state, priority_score, search_values, matches_search, purchase_breakdown
from .opportunity import MANAGER, TERMINAL

RESULTS = [('no_answer', 'No answer'), ('interested', 'Interested'), ('catalog', 'Requested catalogue'),
           ('price', 'Requested price / quotation'), ('later', 'Contact later'), ('declined', 'Declined'), ('other', 'Other')]
REASONS = [('price', 'Price'), ('sizes', 'Sizes unavailable'), ('stock', 'Out of stock'),
           ('competitor', 'Other brand'), ('quality', 'Quality'), ('timing', 'Timing'), ('other', 'Other')]


def followup_access(record, operation='write'):
    record.ensure_one()
    record.check_access(operation)
    if not record.env.user.has_group(MANAGER) and record.user_id != record.env.user:
        raise AccessError(_('Only the assigned employee or a CRM manager can change this customer.'))


class Activity(models.Model):
    _inherit = 'mail.activity'
    sd_managed = fields.Boolean(default=False, copy=False)


class Campaign(models.Model):
    _inherit = 'sansha.crm.campaign'
    contact_gap_days = fields.Integer(default=7, help='Warn when this customer was contacted recently. Does not block contact.')
    no_answer_days = fields.Integer(default=3)
    interested_days = fields.Integer(default=5)
    catalogue_days = fields.Integer(default=5)
    priority_threshold = fields.Float(default=5000, help='Historical sales threshold in the campaign company currency.')

    def action_close(self):
        result = super().action_close()
        self.opportunity_ids.activity_ids.unlink()
        self.env['sansha.crm.commitment'].search([('opportunity_id', 'in', self.opportunity_ids.ids)])._sync_tasks()
        return result

    @api.model
    def _cron_work_refresh(self):
        if not self.env.user.has_group(MANAGER):
            return
        self.search([('state', '=', 'running')]).action_check_purchases()
        requests = self.env['sansha.crm.commitment'].search([
            ('kind', '=', 'demand'), ('state', '=', 'open'), ('stock_notified', '=', False),
            ('opportunity_id.campaign_id.state', '!=', 'closed')])
        requests.action_check_stock()

    @api.constrains('contact_gap_days', 'no_answer_days', 'interested_days', 'catalogue_days', 'priority_threshold')
    def _check_work_policy(self):
        for rec in self:
            if min(rec.contact_gap_days, rec.no_answer_days, rec.interested_days, rec.catalogue_days, rec.priority_threshold) < 0:
                raise ValidationError(_('Reminder periods and priority threshold cannot be negative.'))


class Opportunity(models.Model):
    _inherit = 'sansha.crm.opportunity'
    next_activity_type_id = fields.Many2one('mail.activity.type', string='Next Activity Type',
        domain="['|', ('res_model', '=', False), ('res_model', '=', 'sansha.crm.opportunity')]")
    refusal_reason = fields.Selection(REASONS, tracking=True)
    attribution = fields.Selection([('unknown', 'Not confirmed'), ('related', 'Confirmed related to outreach'),
                                    ('unrelated', 'Unrelated to outreach')], default='unknown', required=True, tracking=True)
    attribution_note = fields.Text(tracking=True)
    attributed_order_id = fields.Many2one('sale.order', string='Order Reviewed for Attribution', check_company=True, tracking=True)
    work_status = fields.Selection([('overdue', 'Overdue'), ('today', 'Today'), ('week', 'Next 7 days'),
        ('later', 'Later'), ('missing', 'No next action'), ('closed', 'Closed / completed')],
        compute='_compute_work', search='_search_work_status')
    next_due_date = fields.Date(compute='_compute_work')
    contact_ids = fields.One2many('sansha.crm.contact', 'opportunity_id', string='Recorded Contacts')
    commitment_ids = fields.One2many('sansha.crm.commitment', 'opportunity_id')
    discount_ids = fields.One2many('sansha.crm.discount', 'opportunity_id')
    order_ids = fields.Many2many('sale.order', compute='_compute_account', string='All Historical Orders')
    history_ids = fields.Many2many('sansha.crm.opportunity', 'sd_account_history_rel', 'source_id', 'history_id',
                                 compute='_compute_account', string='All Campaign History')
    account_contacts = fields.Many2many('sansha.crm.contact', compute='_compute_account', string='Contact History')
    contact_order_ids = fields.Many2many('sale.order', compute='_compute_account', string='Orders Since First Contact')
    contact_order_count = fields.Integer(compute='_compute_account')
    order_count = fields.Integer(compute='_compute_account')
    confirmed_order_count = fields.Integer(compute='_compute_account')
    company_currency_id = fields.Many2one(related='company_id.currency_id')
    historical_sales = fields.Monetary(compute='_compute_account', currency_field='company_currency_id')
    last_order_date = fields.Datetime(compute='_compute_account')
    last_contact_at = fields.Datetime(compute='_compute_account')
    recent_contact_warning = fields.Char(compute='_compute_account')
    priority = fields.Integer(compute='_compute_account', search='_search_priority')
    priority_reason = fields.Char(compute='_compute_account')
    purchase_overview = fields.Html(compute='_compute_account')

    @api.depends('activity_ids.date_deadline', 'stage', 'eligible', 'purchase_detected', 'campaign_id.state', 'activity_ids.user_id')
    def _compute_work(self):
        for rec in self:
            dates = rec.activity_ids.mapped('date_deadline')
            terminal = rec.stage in TERMINAL or not rec.eligible or rec.purchase_detected or rec.campaign_id.state == 'closed'
            rec.work_status = queue_state(fields.Date.context_today(rec), dates, terminal)
            rec.next_due_date = min(dates) if dates else False

    @api.model
    def _search_work_status(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_('Unsupported work queue filter.'))
        values = search_values(value)
        # ORM search keeps company and employee record rules in force. No sudo.
        records = self.search([])
        wanted = records.filtered(lambda r: r.work_status in values)
        return [('id', 'not in' if operator in ('!=', 'not in') else 'in', wanted.ids)]

    @api.model
    def _search_priority(self, operator, value):
        if operator not in ('>=', '>', '=', '!=', '<', '<=', 'in', 'not in'):
            raise UserError(_('Unsupported priority filter.'))
        records = self.search([])
        return [('id', 'in', records.filtered(lambda r: matches_search(r.priority, operator, value)).ids)]

    def _account_members(self):
        self.ensure_one()
        Partner = self.env['res.partner'].with_context(active_test=False)
        if self.account_key.startswith('code:'):
            key = self.account_key[5:]
            # Include archived, newly created and whitespace/case duplicate references.
            candidates = Partner.search([('ref', '!=', False),
                                         ('company_id', 'in', [False, self.company_id.id])])
            return candidates.filtered(lambda p: p.commercial_partner_id == p and (p.ref or '').strip().upper() == key)
        return self.partner_id.with_context(active_test=False)

    def _account_orders(self):
        self.ensure_one()
        return self.env['sale.order'].search([('company_id', '=', self.company_id.id),
            ('partner_id.commercial_partner_id', 'in', self._account_members().ids)], order='date_order desc, id desc')

    def _compute_account(self):
        # Batch by account key and company: dashboard reads should not repeat a
        # complete customer scan for every follow-up. Odoo Sales record rules apply.
        companies = self.company_id.ids
        keys = set(self.mapped('account_key'))
        partners = self.env['res.partner'].with_context(active_test=False).search([
            ('company_id', 'in', [False] + companies)])
        partners = partners.filtered(lambda p: p.commercial_partner_id == p)
        def account_key(partner):
            return 'code:' + partner.ref.strip().upper() if partner.ref and partner.ref.strip() else 'partner:' + str(partner.id)
        members = partners.filtered(lambda p: account_key(p) in keys)
        orders = self.env['sale.order'].search([('company_id', 'in', companies),
            ('partner_id.commercial_partner_id', 'in', members.ids)], order='date_order desc, id desc')
        histories = self.search([('company_id', 'in', companies), ('account_key', 'in', list(keys))])
        all_contacts = self.env['sansha.crm.contact'].search([('opportunity_id', 'in', histories.ids)], order='contact_at desc, id desc')
        order_groups, history_groups, contact_groups = {}, {}, {}
        for order in orders:
            key = (order.company_id.id, account_key(order.partner_id.commercial_partner_id))
            order_groups.setdefault(key, []).append(order.id)
        for history in histories:
            history_groups.setdefault((history.company_id.id, history.account_key), []).append(history.id)
        for contact in all_contacts:
            key = (contact.company_id.id, contact.opportunity_id.account_key)
            contact_groups.setdefault(key, []).append(contact.id)
        for rec in self:
            key = (rec.company_id.id, rec.account_key)
            account_orders = self.env['sale.order'].browse(order_groups.get(key, []))
            confirmed = account_orders.filtered(lambda o: o.state in ('sale', 'done'))
            history = self.browse(history_groups.get(key, []))
            contacts = self.env['sansha.crm.contact'].browse(contact_groups.get(key, []))
            rec.order_ids, rec.history_ids, rec.account_contacts = account_orders, history, contacts
            rec.order_count, rec.confirmed_order_count = len(account_orders), len(confirmed)
            rec.historical_sales = sum(o.currency_id._convert(o.amount_total, rec.company_currency_id,
                rec.company_id, fields.Date.to_date(o.date_order)) for o in confirmed)
            rec.last_order_date = confirmed[:1].date_order
            timestamps = contacts.mapped('contact_at') + history.filtered('last_sent_at').mapped('last_sent_at')
            rec.last_contact_at = max(timestamps) if timestamps else False
            first_contacts = rec.contact_ids.filtered(lambda c: c.outcome != 'no_answer').mapped('contact_at') + ([rec.last_sent_at] if rec.last_sent_at else [])
            rec.contact_order_ids = confirmed.filtered(lambda o: o.date_order >= min(first_contacts)) if first_contacts else self.env['sale.order']
            rec.contact_order_count = len(rec.contact_order_ids)
            gap = rec.campaign_id.contact_gap_days
            rec.recent_contact_warning = (_('This customer was contacted recently (%s). Review the shared history before contacting again.', rec.last_contact_at)
                if gap and rec.last_contact_at and rec.last_contact_at >= fields.Datetime.now() - timedelta(days=gap) else False)
            score, reasons = priority_score(rec.historical_sales, rec.campaign_id.priority_threshold,
                fields.Date.to_date(rec.last_order_date) if rec.last_order_date else None,
                fields.Date.context_today(rec), rec.has_other_sales,
                bool(rec.missing_category_ids or rec.missing_report_category_ids))
            rec.priority, rec.priority_reason = score, '; '.join(reasons) or _('Standard priority')
            lines = confirmed.order_line.filtered(lambda l: not l.display_type and not l.is_downpayment and l.product_uom_qty > 0)
            breakdown = purchase_breakdown({
                'category_id': line.product_id.categ_id.id,
                'category_label': line.product_id.categ_id.display_name,
                'uom_id': line.product_uom_id.id,
                'uom_label': line.product_uom_id.display_name,
                'quantity': line.product_uom_qty,
            } for line in lines)
            rows = [Markup('<li>{}: {} {}</li>').format(cat, qty, unit) for cat, qty, unit in breakdown]
            rec.purchase_overview = Markup('<p>Confirmed Sales Orders; all dates. Totals include taxes, exclude cancelled orders, returns and POS. Only orders permitted by your Odoo access are shown.</p><ul>{}</ul>').format(Markup('').join(rows))

    def action_log_contact(self):
        self.ensure_one()
        followup_access(self)
        return {'type': 'ir.actions.act_window', 'name': _('Log Contact'), 'res_model': 'sansha.crm.contact.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_opportunity_id': self.id}}

    def action_order_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('All Historical Orders'), 'res_model': 'sale.order',
                'view_mode': 'list,form', 'domain': [('id', 'in', self._account_orders().ids)], 'context': {'create': False}}

    def action_account_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Customer History'), 'res_model': self._name,
                'view_mode': 'list,form', 'domain': [('account_key', '=', self.account_key), ('company_id', '=', self.company_id.id)], 'context': {}}

    def action_new_commitment(self):
        self.ensure_one()
        followup_access(self)
        return {'type': 'ir.actions.act_window', 'name': _('Customer Commitment'), 'res_model': 'sansha.crm.commitment',
                'view_mode': 'form', 'target': 'new', 'context': {'default_opportunity_id': self.id}}

    def action_new_discount(self):
        self.ensure_one()
        followup_access(self)
        return {'type': 'ir.actions.act_window', 'name': _('Request Discount Approval'), 'res_model': 'sansha.crm.discount',
                'view_mode': 'form', 'target': 'new', 'context': {'default_opportunity_id': self.id}}

    def write(self, vals):
        if vals.get('next_activity_type_id'):
            kind = self.env['mail.activity.type'].browse(vals['next_activity_type_id'])
            if kind.res_model and kind.res_model != self._name:
                raise ValidationError(_('Choose an activity type for customer follow-ups.'))
        if vals.get('attribution', self.attribution if len(self) == 1 else 'unknown') == 'related' or vals.get('attributed_order_id'):
            for rec in self:
                order = self.env['sale.order'].browse(vals.get('attributed_order_id') or rec.attributed_order_id.id)
                if not order or order not in rec._account_orders() or order.state not in ('sale', 'done'):
                    raise ValidationError(_('Choose a confirmed order of this customer and company.'))
                contacts = self.env['sansha.crm.contact'].search([('opportunity_id', '=', rec.id), ('outcome', '!=', 'no_answer')])
                timestamps = contacts.mapped('contact_at') + ([rec.last_sent_at] if rec.last_sent_at else [])
                if not timestamps or order.date_order < min(timestamps):
                    raise ValidationError(_('The attributed order must follow a recorded successful contact or sent email in this campaign.'))
                if not vals.get('attribution_note', rec.attribution_note):
                    raise ValidationError(_('Explain why this order is related to outreach.'))
        return super().write(vals)

    def action_mark_sent(self):
        # The original method stores the exact recipient and message in chatter.
        result = super().action_mark_sent()
        for rec in self:
            self.env['sansha.crm.contact'].create({'opportunity_id': rec.id, 'channel': 'email', 'outcome': 'other',
                'note': _('Email manually marked as sent. See the saved recipient and message in this follow-up history.')})
        return result

    def unlink(self):
        self.env['sansha.crm.contact'].search([('opportunity_id', 'in', self.ids)])._delete_with_followups()
        self.env['sansha.crm.commitment'].search([('opportunity_id', 'in', self.ids)]).unlink()
        self.env['sansha.crm.discount'].search([('opportunity_id', 'in', self.ids)]).unlink()
        return super().unlink()


class Contact(models.Model):
    _name = 'sansha.crm.contact'
    _description = 'Recorded Customer Contact'
    _order = 'contact_at desc, id desc'
    _check_company_auto = True

    opportunity_id = fields.Many2one('sansha.crm.opportunity', required=True, ondelete='cascade', check_company=True, index=True)
    company_id = fields.Many2one(related='opportunity_id.company_id', store=True, index=True)
    user_id = fields.Many2one(related='opportunity_id.user_id', store=True, index=True, string='Current Customer Owner')
    partner_id = fields.Many2one(related='opportunity_id.partner_id')
    campaign_id = fields.Many2one(related='opportunity_id.campaign_id')
    author_id = fields.Many2one('res.users', required=True, readonly=True, default=lambda self: self.env.user)
    contact_at = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True, index=True)
    channel = fields.Selection([('call', 'Phone Call'), ('email', 'Email'), ('meeting', 'Meeting'), ('other', 'Other')], required=True, default='call')
    outcome = fields.Selection(RESULTS, required=True)
    refusal_reason = fields.Selection(REASONS)
    note = fields.Text(required=True)
    next_contact_date = fields.Date(readonly=True)
    completed_task_count = fields.Integer(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            rec = self.env['sansha.crm.opportunity'].browse(vals.get('opportunity_id')).exists()
            followup_access(rec)
            vals.update(author_id=self.env.uid, contact_at=fields.Datetime.now(), completed_task_count=0)
            if not (vals.get('note') or '').strip():
                raise ValidationError(_('Write the contact result.'))
            if vals.get('outcome') == 'declined' and not vals.get('refusal_reason'):
                raise ValidationError(_('Select the reason for declining.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Recorded contacts are an audit history. Add a correction as a new contact or note.'))

    def unlink(self):
        raise AccessError(_('Recorded contacts can only be removed when their follow-up is deleted by a manager.'))

    def _record_completed_tasks(self, count):
        self.ensure_one()
        followup_access(self.opportunity_id)
        return super().write({'completed_task_count': count})

    def _delete_with_followups(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a manager can delete customer history.'))
        return super().unlink()


class Commitment(models.Model):
    _name = 'sansha.crm.commitment'
    _description = 'Customer Promise, Demand or Seasonal Reminder'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'due_date, id desc'
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    opportunity_id = fields.Many2one('sansha.crm.opportunity', required=True, ondelete='cascade', check_company=True, index=True)
    partner_id = fields.Many2one(related='opportunity_id.partner_id')
    company_id = fields.Many2one(related='opportunity_id.company_id', store=True, index=True)
    user_id = fields.Many2one(related='opportunity_id.user_id', store=True, index=True)
    kind = fields.Selection([('promise', 'Company Promise'), ('demand', 'Stock Request'), ('season', 'Seasonal Reminder')], required=True, default='promise')
    due_date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    note = fields.Text()
    product_id = fields.Many2one('product.product', string='Exact Product Variant')
    quantity = fields.Float(default=1, help='In the product default unit of measure.')
    product_uom_id = fields.Many2one(related='product_id.uom_id')
    stock_notified = fields.Boolean(readonly=True, copy=False)
    state = fields.Selection([('open', 'Open'), ('done', 'Done'), ('cancelled', 'Cancelled')], default='open', required=True, tracking=True)

    @api.constrains('kind', 'product_id', 'quantity')
    def _check_demand(self):
        for rec in self:
            if rec.kind == 'demand' and (not rec.product_id or rec.quantity <= 0):
                raise ValidationError(_('A stock request requires an exact variant and a positive quantity.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            followup_access(self.env['sansha.crm.opportunity'].browse(vals.get('opportunity_id')))
            if self.env['sansha.crm.opportunity'].browse(vals['opportunity_id']).campaign_id.state == 'closed':
                raise UserError(_('Create requests on an open campaign.'))
            if vals.get('state', 'open') != 'open' or vals.get('stock_notified'):
                raise AccessError(_('Create an open request first.'))
        records = super().create(vals_list)
        records._sync_tasks()
        return records

    def write(self, vals):
        if 'opportunity_id' in vals or 'stock_notified' in vals:
            raise AccessError(_('Customer and stock-notification status cannot be edited directly.'))
        for rec in self:
            followup_access(rec.opportunity_id)
        result = super().write(vals)
        if {'state', 'due_date', 'name'}.intersection(vals):
            self._sync_tasks()
        if {'product_id', 'quantity'}.intersection(vals):
            super().write({'stock_notified': False})
        return result

    def _sync_tasks(self):
        for rec in self:
            tasks = rec.activity_ids.filtered('sd_managed')
            if rec.state != 'open' or not rec.user_id or rec.opportunity_id.campaign_id.state == 'closed':
                tasks.unlink()
                continue
            vals = {'user_id': rec.user_id.id, 'date_deadline': rec.due_date, 'summary': rec.name, 'sd_managed': True}
            if tasks:
                tasks[:1].write(vals)
                tasks[1:].unlink()
            else:
                rec.activity_schedule('mail.mail_activity_data_todo', **vals)

    def action_done(self):
        self.write({'state': 'done'})

    def action_check_stock(self):
        for rec in self.filtered(lambda r: r.kind == 'demand' and r.state == 'open' and not r.stock_notified):
            followup_access(rec.opportunity_id)
            product = rec.product_id.with_company(rec.company_id).with_context(allowed_company_ids=[rec.company_id.id])
            if product.free_qty >= rec.quantity:
                super(Commitment, rec).write({'stock_notified': True})
                rec.message_post(body=_('Available stock now covers the requested quantity. Contact the customer; stock has not been reserved.'), subtype_xmlid='mail.mt_note')
                rec.due_date = fields.Date.context_today(rec)
        return True

    def unlink(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a manager can delete commitments.'))
        self.check_access('unlink')
        self.activity_ids.unlink()
        return super().unlink()


class Discount(models.Model):
    _name = 'sansha.crm.discount'
    _description = 'Discount Approval Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(required=True, default='Discount request')
    opportunity_id = fields.Many2one('sansha.crm.opportunity', required=True, ondelete='cascade', check_company=True, index=True)
    company_id = fields.Many2one(related='opportunity_id.company_id', store=True, index=True)
    user_id = fields.Many2one(related='opportunity_id.user_id', store=True, index=True)
    partner_id = fields.Many2one(related='opportunity_id.partner_id')
    requested_by = fields.Many2one('res.users', readonly=True, default=lambda self: self.env.user)
    approved_by = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    percent = fields.Float(required=True)
    valid_until = fields.Date(required=True)
    terms = fields.Text(required=True, help='Products, quantities, exclusions and reason for the discount.')
    state = fields.Selection([('pending', 'Pending Approval'), ('approved', 'Approved'), ('rejected', 'Rejected')], default='pending', required=True, readonly=True, tracking=True)

    @api.constrains('percent', 'valid_until')
    def _check_percent(self):
        for rec in self:
            if not 0 < rec.percent <= 100:
                raise ValidationError(_('The discount must be greater than zero and at most 100 percent.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            followup_access(self.env['sansha.crm.opportunity'].browse(vals.get('opportunity_id')))
            if vals.get('state', 'pending') != 'pending' or vals.get('approved_by') or vals.get('approved_at'):
                raise AccessError(_('Submit a pending approval request first.'))
            vals['requested_by'] = self.env.uid
            if not vals.get('valid_until') or fields.Date.to_date(vals['valid_until']) < fields.Date.context_today(self):
                raise ValidationError(_('Choose a current or future expiry date.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'state', 'approved_by', 'approved_at', 'requested_by', 'opportunity_id'}.intersection(vals):
            raise AccessError(_('Use the approval buttons. Customer and approval history are fixed.'))
        for rec in self:
            followup_access(rec.opportunity_id)
            if rec.state != 'pending' and {'name', 'percent', 'valid_until', 'terms'}.intersection(vals):
                raise UserError(_('Submit a new request to change approved or rejected terms.'))
        return super().write(vals)

    def _decide(self, state):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a Sansha CRM manager can approve or reject discounts.'))
        self.check_access('write')
        for rec in self:
            if rec.state != 'pending':
                raise UserError(_('This request has already been decided.'))
            if state == 'approved' and rec.valid_until < fields.Date.context_today(rec):
                raise UserError(_('This discount request has expired.'))
            super(Discount, rec).write({'state': state, 'approved_by': self.env.uid, 'approved_at': fields.Datetime.now()})
            rec.message_post(body=_('Discount request %(state)s by %(manager)s. This approval does not change order prices or create a promo code.', state=state, manager=self.env.user.display_name), subtype_xmlid='mail.mt_note')
        return True

    def action_approve(self):
        return self._decide('approved')

    def action_reject(self):
        return self._decide('rejected')

    def unlink(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a manager can delete discount requests.'))
        self.activity_ids.unlink()
        return super().unlink()
