"""One shared alert per company/customer; three calendar months without orders."""
from collections import defaultdict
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
        for rec in self:
            # Company CRM members only; portal/inactive users are excluded.
            users = self.env['res.users'].sudo().search([
                ('active', '=', True), ('share', '=', False), ('company_ids', 'in', rec.company_id.ids)])
            users = users.filtered(lambda u: u.has_group(GROUP))
            if not users:
                continue
            rec.message_notify(partner_ids=users.partner_id.ids,
                subject=_('No orders for three months: %s', rec.name),
                body=_('Company: %(company)s. Customer: %(customer)s. Last confirmed order: %(date)s. Open Sansha CRM → Customers Without Orders and take this customer into work.',
                       company=rec.company_id.display_name, customer=rec.name, date=rec.last_order_date),
                subtype_xmlid='mail.mt_note')
            rec.notified_at = fields.Datetime.now()

    @api.model
    def _cron_scan(self):
        # Private scheduled entry point. Global scan is restricted to system cron.
        if not self.env.su:
            raise AccessError(_('The inactivity scan must run as the system scheduled action.'))
        today = fields.Date.context_today(self)
        cutoff = today - relativedelta(months=3)
        for company in self.env['res.company'].search([]):
            # Serialize scans per company, including first creation of an alert.
            self.env.cr.execute('SELECT id FROM res_company WHERE id = %s FOR UPDATE', [company.id])
            grouped = defaultdict(list)
            orders = self.env['sale.order'].with_context(active_test=False).search([
                ('company_id', '=', company.id), ('state', 'in', ['sale', 'done'])], order='date_order desc,id desc')
            for order in orders:
                partner = order.partner_id.commercial_partner_id
                if partner.company_id and partner.company_id != company:
                    continue
                code = (partner.ref or '').strip().upper()
                key = 'code:' + code if code else 'partner:' + str(partner.id)
                grouped[key].append(order)
            Alert = self.with_company(company)
            existing = {a.account_key: a for a in Alert.search([('company_id', '=', company.id)])}
            for key, history in grouped.items():
                last = history[0]
                alert = existing.get(key)
                if fields.Date.to_date(last.date_order) > cutoff:
                    if alert and alert.state != 'resolved':
                        alert.write({'state': 'resolved', 'last_order_date': last.date_order})
                    continue
                if not alert:
                    alert = Alert.create({'company_id': company.id, 'partner_id': last.partner_id.commercial_partner_id.id,
                        'account_key': key, 'name': last.partner_id.commercial_partner_id.display_name,
                        'last_order_date': last.date_order})
                elif alert.state == 'resolved':
                    alert.write({'state': 'open', 'claimed_by_id': False, 'notified_at': False,
                                 'last_order_date': last.date_order})
                if not alert.notified_at or (alert.state == 'open' and
                    (fields.Datetime.now() - alert.notified_at).days >= 7):
                    alert._notify_team()
            # Cancellations/deleted orders must not leave obsolete alerts active.
            obsolete = Alert.search([('company_id', '=', company.id), ('state', '!=', 'resolved'),
                                     ('account_key', 'not in', list(grouped))])
            obsolete.write({'state': 'resolved'})
