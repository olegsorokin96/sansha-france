import base64
from datetime import timedelta
from email.message import EmailMessage
from email.policy import SMTP
from markupsafe import Markup

from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from ..core import language_for
from .campaign import LANGUAGES, NO_ORDER_TEMPLATES
from .report_category import report_value

MANAGER = 'sansha_sales_development.group_manager'
TERMINAL = {'not_suitable', 'order_received'}


class Opportunity(models.Model):
    _name = 'sansha.crm.opportunity'
    _description = 'Customer Category Follow-up'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'next_action_date asc, id desc'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True)
    campaign_id = fields.Many2one('sansha.crm.campaign', required=True, ondelete='restrict', index=True, check_company=True)
    company_id = fields.Many2one(related='campaign_id.company_id', store=True, index=True)
    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict', index=True, check_company=True)
    account_key = fields.Char(required=True, readonly=True, index=True)
    member_partner_ids = fields.Many2many('res.partner', string='Source Customer Records', readonly=True)
    owner_conflict = fields.Boolean(compute='_compute_duplicate_info', store=True)
    alternate_emails = fields.Text(compute='_compute_duplicate_info', store=True)
    reference = fields.Char(related='partner_id.ref', string='Customer Code')
    customer_type_id = fields.Many2one(related='partner_id.sd_customer_type_id', string='Customer Type')
    user_id = fields.Many2one(related='partner_id.user_id', store=True, readonly=True, index=True, string='Assigned Employee')
    country_id = fields.Many2one(related='partner_id.country_id', store=True, index=True)
    eligible = fields.Boolean(default=True, readonly=True, index=True)
    missing_category_ids = fields.Many2many('product.category', string='Missing Categories', readonly=True)
    missing_report_category_ids = fields.Many2many('sansha.report.category', string='Missing Classification Values', readonly=True)
    has_other_sales = fields.Boolean(readonly=True)
    last_purchase_at = fields.Datetime(readonly=True)
    stage = fields.Selection([('review', 'Needs review'), ('ready', 'Ready to send'), ('sent', 'Sent manually'),
        ('interested', 'Interested'), ('followup', 'Follow-up'), ('not_suitable', 'Not suitable'),
        ('order_received', 'Order received manually')], default='review', required=True, tracking=True, index=True)
    email_to = fields.Char(string='Recipient Email', tracking=True)
    language = fields.Selection(LANGUAGES, required=True, default='en')
    subject = fields.Char()
    body = fields.Text(string='Email Draft')
    note = fields.Text(string='Employee Note', tracking=True)
    next_action_date = fields.Date(default=fields.Date.context_today, tracking=True, index=True)
    last_sent_at = fields.Datetime(readonly=True, tracking=True)
    purchase_detected = fields.Boolean(readonly=True, tracking=True)
    detected_order_id = fields.Many2one('sale.order', readonly=True, check_company=True)
    purchase_checked_at = fields.Datetime(readonly=True)
    _campaign_customer_unique = models.Constraint('UNIQUE(campaign_id, account_key)', 'A customer can only appear once per campaign.')

    @api.depends('campaign_id.name', 'partner_id.name')
    def _compute_name(self):
        for rec in self:
            rec.name = '%s — %s' % (rec.partner_id.name or '', rec.campaign_id.name or '')

    @api.depends('member_partner_ids.user_id', 'member_partner_ids.email')
    def _compute_duplicate_info(self):
        for rec in self:
            rec.owner_conflict = len(rec.member_partner_ids.user_id) > 1
            rec.alternate_emails = '\n'.join(sorted({p.email for p in rec.member_partner_ids if p.email}))

    @api.constrains('partner_id', 'campaign_id', 'missing_category_ids', 'missing_report_category_ids', 'member_partner_ids', 'account_key')
    def _check_customer(self):
        for rec in self:
            if rec.partner_id != rec.partner_id.commercial_partner_id:
                raise ValidationError(_('Use the commercial customer account, not a delivery/contact address.'))
            expected_key = 'code:' + rec.partner_id.ref.strip().upper() if rec.partner_id.ref and rec.partner_id.ref.strip() else 'partner:' + str(rec.partner_id.id)
            if rec.account_key != expected_key:
                raise ValidationError(_('The account key must match the canonical customer reference.'))
            if rec.partner_id not in rec.member_partner_ids:
                raise ValidationError(_('Source records must include the canonical customer.'))
            if any(p != p.commercial_partner_id or (p.company_id and p.company_id != rec.company_id) for p in rec.member_partner_ids):
                raise ValidationError(_('Source records must be commercial accounts of this company or shared accounts.'))
            if any((('code:' + p.ref.strip().upper()) if p.ref and p.ref.strip() else ('partner:' + str(p.id))) != rec.account_key for p in rec.member_partner_ids):
                raise ValidationError(_('All source records must have the same normalised customer code.'))
            if rec.missing_report_category_ids - rec.campaign_id.report_category_ids:
                raise ValidationError(_('Missing report categories must belong to this campaign.'))
            if rec.missing_category_ids - rec.campaign_id.category_ids:
                raise ValidationError(_('Missing categories must belong to this campaign.'))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec.write({'language': language_for(rec.partner_id.lang, rec.country_id.code), 'email_to': rec.partner_id.email or ''})
            rec.action_prepare_draft()
            rec._sync_activity()
        return records

    def write(self, vals):
        if {'campaign_id', 'partner_id', 'account_key'}.intersection(vals):
            raise UserError(_('Customer and campaign are fixed. Create another follow-up instead.'))
        if not self.env.user.has_group(MANAGER):
            allowed = {'stage', 'email_to', 'language', 'subject', 'body', 'note', 'next_action_date', 'next_activity_type_id', 'refusal_reason', 'attribution', 'attribution_note', 'attributed_order_id', 'primary_person_id'}
            if set(vals) - allowed:
                raise AccessError(_('This field may only be changed by a Sales Development manager.'))
        if vals.get('stage') == 'ready':
            for rec in self:
                if not rec.user_id or not vals.get('email_to', rec.email_to) or not vals.get('subject', rec.subject) or not vals.get('body', rec.body):
                    raise UserError(_('Assign an employee and complete the recipient, subject and message first.'))
        if vals.get('stage') == 'sent' and any(r.stage != 'sent' for r in self):
            raise UserError(_('Use Mark as Sent Manually to record an email snapshot.'))
        result = super().write(vals)
        if {'stage', 'next_action_date', 'eligible', 'purchase_detected', 'next_activity_type_id'}.intersection(vals):
            self._sync_activity()
        return result

    def _sync_activity(self):
        activity_type = self.env.ref('sansha_sales_development.activity_followup')
        for rec in self:
            owned = rec.activity_ids.filtered(lambda a: a.sd_managed or a.activity_type_id == activity_type)
            if not rec.user_id or not rec.user_id.has_group('sansha_sales_development.group_user') or not rec.eligible or rec.purchase_detected or rec.stage in TERMINAL or not rec.next_action_date or rec.campaign_id.state == 'closed':
                owned.unlink()
                continue
            values = {'user_id': rec.user_id.id, 'date_deadline': rec.next_action_date,
                      'summary': _('Customer follow-up: %s', rec.campaign_id.name), 'sd_managed': True,
                      'activity_type_id': (rec.next_activity_type_id or activity_type).id}
            if owned:
                owned[:1].write(values)
                owned[1:].unlink()
            else:
                rec.activity_schedule(**values)

    def action_prepare_draft(self):
        for rec in self:
            template = rec.campaign_id.template_ids.filtered(lambda t: t.language == rec.language)[:1]
            template = template or rec.campaign_id.template_ids.filtered(lambda t: t.language == 'en')[:1]
            if not template:
                raise UserError(_('Add an English template to the campaign.'))
            lang = self.env['res.lang'].search([('code', '=like', rec.language + '%')], limit=1)
            cats = (rec.missing_report_category_ids or rec.campaign_id.report_category_ids) if rec.campaign_id.category_source == 'report' else (rec.missing_category_ids or rec.campaign_id.category_ids)
            if lang:
                cats = cats.with_context(lang=lang.code)
            replacements = {'{categories}': ', '.join(cats.mapped('name')), '{customer}': rec.partner_id.name or ''}
            if rec.campaign_id.activity_scope == 'inactive':
                defaults = NO_ORDER_TEMPLATES.get(rec.language, NO_ORDER_TEMPLATES['en'])
                subject, body = template.inactive_subject or defaults[0], template.inactive_body or defaults[1]
            else:
                subject, body = template.subject, template.body
            for key, value in replacements.items():
                subject, body = subject.replace(key, value), body.replace(key, value)
            rec.write({'subject': subject, 'body': body})
        return True

    def _check_outreach(self):
        self.ensure_one()
        if not self.eligible or self.purchase_detected or self.campaign_id.state != 'running':
            raise UserError(_('This follow-up is not open for initial outreach. Review its history.'))
        if self.owner_conflict:
            raise UserError(_('Duplicate customer records have different salespeople. Ask a manager to assign this customer code.'))
        if not self.user_id or not self.email_to or not self.subject or not self.body:
            raise UserError(_('Complete the employee, recipient, subject and message first.'))
        if any(c in self.email_to + self.subject for c in '\r\n'):
            raise UserError(_('Email headers cannot contain line breaks.'))

    def action_download_email(self):
        self.ensure_one()
        self._check_outreach()
        message = EmailMessage(policy=SMTP)
        message['To'], message['Subject'], message['X-Unsent'] = self.email_to, self.subject, '1'
        message.set_content(self.body)
        attachment = self.env['ir.attachment'].create({'name': 'Sansha_%s.eml' % self.id, 'type': 'binary',
            'datas': base64.b64encode(message.as_bytes()), 'mimetype': 'message/rfc822',
            'res_model': self._name, 'res_id': self.id})
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id, 'target': 'self'}

    def action_mark_sent(self):
        for rec in self:
            rec._check_outreach()
            super(Opportunity, rec).write({'stage': 'sent', 'last_sent_at': fields.Datetime.now(),
                'next_action_date': fields.Date.context_today(rec) + timedelta(days=rec.campaign_id.followup_days)})
            rec.message_post(body=Markup('<p><b>{}</b></p><p>{}<br/>{}</p><pre>{}</pre>').format(
                _('Email marked as sent manually'), rec.email_to, rec.subject, rec.body), subtype_xmlid='mail.mt_note')
            rec._sync_activity()
        return True

    def _check_new_purchases(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a manager can check purchases.'))
        for rec in self:
            category_ids = []
            if rec.campaign_id.activity_scope != 'inactive':
                cats = rec.missing_category_ids
                domain = [('id', 'child_of', cats.ids)] if rec.campaign_id.include_children else [('id', 'in', cats.ids)]
                category_ids = self.env['product.category'].search(domain).ids
            line_domain = [
                ('company_id', '=', rec.company_id.id), ('state', 'in', ['sale', 'done']),
                ('order_id.partner_id.commercial_partner_id', 'in', (rec.member_partner_ids or rec.partner_id).ids),
                ('order_id.date_order', '>=', rec.create_date), ('order_id.date_order', '<=', fields.Datetime.now()),
                ('product_uom_qty', '>', 0),
                ('display_type', '=', False), ('is_downpayment', '=', False),
            ]
            Line = self.env['sale.order.line']
            order = self.env['sale.order']
            if rec.campaign_id.activity_scope == 'inactive':
                order = self.env['sale.order'].search([
                    ('company_id', '=', rec.company_id.id), ('state', 'in', ['sale', 'done']),
                    ('partner_id.commercial_partner_id', 'in', (rec.member_partner_ids or rec.partner_id).ids),
                    ('date_order', '>=', rec.create_date.replace(microsecond=0)), ('date_order', '<=', fields.Datetime.now()),
                ], order='date_order desc, id desc', limit=1)
                line = Line.browse()
            elif rec.campaign_id.category_source == 'report':
                keys = set(rec.missing_report_category_ids.mapped('key'))
                line = Line.browse()
                cursor = 0
                while True:
                    batch = Line.search(line_domain + [('id', '>', cursor)], order='id', limit=1000)
                    if not batch:
                        break
                    line = batch.filtered(lambda l: report_value(l.product_id, rec.campaign_id.report_field_id)[0] in keys)[:1]
                    if line:
                        break
                    cursor = batch[-1].id
            else:
                line = Line.search(line_domain + [('product_id.categ_id', 'in', category_ids)], order='id desc', limit=1)
            order = order or line.order_id
            vals = {'purchase_checked_at': fields.Datetime.now()}
            if order:
                vals.update(purchase_detected=True, detected_order_id=order.id)
            rec.write(vals)
            if order:
                rec.message_post(body=_('New confirmed order found: %s. This does not establish campaign attribution. Review the customer before any further outreach.', order.name), subtype_xmlid='mail.mt_note')
        return True

    def unlink(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a Sansha CRM manager can delete customer follow-ups.'))
        self.check_access('unlink')
        # Only activities and attachments on these follow-up entries are removed.
        self.activity_ids.unlink()
        self.env['ir.attachment'].search([
            ('res_model', '=', self._name), ('res_id', 'in', self.ids),
        ]).unlink()
        return super().unlink()

    def action_assign(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a manager can assign customers.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'sansha.crm.assignment',
                'name': _('Assign or Transfer Customers'), 'view_mode': 'form', 'target': 'new',
                'context': {'default_opportunity_ids': [Command.set(self.ids)]}}
