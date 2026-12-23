"""On-demand W/S inactivity lists; no scheduled alerts or notifications."""
from dateutil.relativedelta import relativedelta
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

GROUP = 'sansha_sales_development.group_user'
MANAGER = 'sansha_sales_development.group_manager'


class InactivityAlert(models.Model):
    _name = 'sansha.crm.inactivity'
    _description = 'Customer Without Orders — Shared Alert'
    _inherit = ['mail.thread']
    _mail_post_access = 'read'
    _order = 'last_order_date, id'

    active = fields.Boolean(default=True)
    name = fields.Char(required=True, readonly=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, index=True)
    partner_id = fields.Many2one('res.partner', required=True, readonly=True)
    account_key = fields.Char(required=True, readonly=True, index=True)
    last_order_date = fields.Datetime(required=True, readonly=True)
    state = fields.Selection([('open', 'Unclaimed'), ('claimed', 'In Progress'), ('resolved', 'New Order Received')], default='open', required=True, readonly=True, tracking=True)
    claimed_by_id = fields.Many2one('res.users', readonly=True, tracking=True)
    notified_at = fields.Datetime(readonly=True)
    _account_unique = models.Constraint('UNIQUE(company_id, account_key)', 'A shared customer alert already exists.')

    def _authorize(self):
        self.ensure_one()
        if not self.env.user.has_group(GROUP):
            raise AccessError(_('Sansha CRM access is required.'))
        self.check_access('read')
        if self.company_id not in self.env.companies:
            raise AccessError(_('Switch to an allowed company.'))

    def action_claim(self):
        self._authorize()
        # Lock before reading state so two employees cannot claim concurrently.
        self.env.cr.execute('SELECT id FROM sansha_crm_inactivity WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset(['state', 'claimed_by_id'])
        if self.state != 'open':
            raise UserError(_('This alert is already claimed or resolved. Refresh the list.'))
        self.sudo().write({'state': 'claimed', 'claimed_by_id': self.env.uid})
        self.message_post(body=_('Taken into work by %s.', self.env.user.display_name), subtype_xmlid='mail.mt_note')
        return True

    def action_release(self):
        self._authorize()
        self.env.cr.execute('SELECT id FROM sansha_crm_inactivity WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset(['state', 'claimed_by_id'])
        if self.state != 'claimed' or (self.claimed_by_id != self.env.user and not self.env.user.has_group(MANAGER)):
            raise AccessError(_('Only the claimant or a CRM manager can release this alert.'))
        self.sudo().write({'state': 'open', 'claimed_by_id': False})
        return True

    def action_open_customer(self):
        self._authorize()
        self.partner_id.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'res.partner',
                'res_id': self.partner_id.id, 'view_mode': 'form'}

    def _notify_team(self):
        # Compatibility: even an old caller must not send inactivity messages.
        return False

    @api.model
    def _cron_scan(self):
        # Kept for previously installed scheduled actions. No background work.
        return False

    @api.model
    def _disable_inactivity_cron(self):
        cron = self.env.ref('sansha_sales_development.cron_sd_inactivity', raise_if_not_found=False)
        if cron:
            cron.sudo().write({'active': False})

    @api.model
    def action_open_period(self, months=3):
        if not self.env.user.has_group(GROUP):
            raise AccessError(_('Sansha CRM access is required.'))
        if months not in (3, 6, 12):
            raise UserError(_('Choose 3, 6 or 12 months.'))
        self._refresh_manual()
        cutoff = fields.Date.context_today(self) - relativedelta(months=months)
        # Include the entire boundary day, including orders placed after midnight.
        end = fields.Datetime.to_datetime(cutoff) + relativedelta(days=1)
        domain = [('company_id', '=', self.env.company.id), ('active', '=', True),
                  ('last_order_date', '<', fields.Datetime.to_string(end))]
        if months != 12:
            older = fields.Date.context_today(self) - relativedelta(months=6 if months == 3 else 12)
            boundary = fields.Datetime.to_datetime(older) + relativedelta(days=1)
            domain.append(('last_order_date', '>=', fields.Datetime.to_string(boundary)))
        titles = {3: _('W / S — No Orders: 3 to 6 Months'),
                  6: _('W / S — No Orders: 6 to 12 Months'),
                  12: _('W / S — No Orders: 12 Months or More')}
        return {'type': 'ir.actions.act_window', 'name': titles[months],
                'res_model': self._name, 'view_mode': 'list,form', 'domain': domain,
                'context': {'create': False, 'edit': False, 'delete': False}}

    @api.model
    def _refresh_manual(self):
        if not self.env.user.has_group(GROUP):
            raise AccessError(_('Sansha CRM access is required.'))
        company = self.env.company
        # All company CRM employees may view these limited shared summaries.
        # Elevation never returns order contents or grants access to source orders.
        Summary = self.sudo().with_context(tracking_disable=True, mail_create_nosubscribe=True)
        self.env.cr.execute('SELECT id FROM res_company WHERE id = %s FOR UPDATE', [company.id])
        orders = self.env['sale.order'].sudo().with_context(active_test=False)._read_group([
            ('company_id', '=', company.id), ('state', 'in', ['sale', 'done'])],
            ['partner_id'], ['date_order:max'])
        latest = {}
        for order_partner, date in orders:
            partner = order_partner.commercial_partner_id
            code = (partner.ref or '').strip().upper()
            if not code.startswith(('W', 'S')) or (partner.company_id and partner.company_id != company):
                continue
            key = 'code:' + code
            if key not in latest or date > latest[key][1]:
                latest[key] = (partner, date)
        existing = {a.account_key: a for a in Summary.with_context(active_test=False).search([
            ('company_id', '=', company.id)])}
        cutoff = fields.Date.context_today(self) - relativedelta(months=3)
        keep = []
        for key, (partner, date) in latest.items():
            if fields.Date.to_date(date) > cutoff:
                continue
            vals = {'name': partner.display_name, 'partner_id': partner.id,
                    'last_order_date': date, 'active': True}
            record = existing.get(key)
            if record:
                record.write(vals)
            else:
                record = Summary.create(dict(vals, company_id=company.id, account_key=key))
            keep.append(record.id)
        Summary.search([('company_id', '=', company.id), ('active', '=', True), ('id', 'not in', keep)]).write({'active': False})
        return True
