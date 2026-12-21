"""Read-through customer history. Never copy messages or bypass record rules."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError
from odoo.fields import Domain

GROUP = 'sansha_sales_development.group_user'


class CustomerHub(models.Model):
    _inherit = 'res.partner'

    sd_history_ids = fields.Many2many('mail.message', compute='_compute_sd_hub', compute_sudo=False, groups=GROUP)
    sd_recorded_contact_ids = fields.Many2many('sansha.crm.contact', compute='_compute_sd_hub', compute_sudo=False, groups=GROUP)
    sd_history_company_id = fields.Many2one('res.company', compute='_compute_sd_hub', compute_sudo=False, groups=GROUP)

    def _sd_hub_company(self):
        self.ensure_one()
        if not self.env.user.has_group(GROUP):
            raise AccessError(_('Sansha CRM access is required.'))
        self.check_access('read')
        company = self.env.company
        if self.commercial_partner_id.company_id and self.commercial_partner_id.company_id != company:
            raise AccessError(_('Switch to the contact company to view its customer history.'))
        return company

    def _sd_hub_members(self):
        company = self._sd_hub_company()
        partner = self.commercial_partner_id
        code = (partner.ref or '').strip().upper()
        if not code:
            return partner
        candidates = self.env['res.partner'].with_context(active_test=False).search([
            ('ref', '!=', False), ('company_id', 'in', [False, company.id])])
        return candidates.filtered(lambda p: p == p.commercial_partner_id and (p.ref or '').strip().upper() == code)

    def _sd_hub_followups(self):
        company = self._sd_hub_company()
        partner = self.commercial_partner_id
        code = (partner.ref or '').strip().upper()
        key = 'code:' + code if code else 'partner:' + str(partner.id)
        return self.env['sansha.crm.opportunity'].with_context(active_test=False).search([
            ('company_id', '=', company.id), ('account_key', '=', key)])

    def _sd_hub_sources(self):
        company = self._sd_hub_company()
        members = self._sd_hub_members()
        people = self.env['res.partner'].with_context(active_test=False).search([
            ('commercial_partner_id', 'in', members.ids), ('company_id', 'in', [False, company.id])])
        sources = {'res.partner': people.ids}
        orders = self.env['sale.order']
        if orders.has_access('read'):
            sources['sale.order'] = orders.search([
                ('company_id', '=', company.id), ('partner_id.commercial_partner_id', 'in', members.ids)]).ids
        followups = self._sd_hub_followups()
        sources[followups._name] = followups.ids
        for name in ('sansha.crm.offer', 'sansha.crm.sample', 'sansha.crm.person',
                     'sansha.crm.interview', 'sansha.crm.commitment'):
            model = self.env[name]
            if model.has_access('read'):
                sources[name] = model.with_context(active_test=False).search([
                    ('company_id', '=', company.id), ('opportunity_id', 'in', followups.ids)]).ids
        return sources

    def _sd_hub_message_domain(self):
        sources = self._sd_hub_sources()
        return Domain.OR([Domain([('model', '=', model), ('res_id', 'in', ids)])
                          for model, ids in sources.items() if ids]) & Domain([
                              ('message_type', '!=', 'user_notification')])

    @api.depends('ref', 'commercial_partner_id', 'commercial_partner_id.ref')
    @api.depends_context('company', 'uid')
    def _compute_sd_hub(self):
        for partner in self:
            partner.sd_history_company_id = self.env.company
            partner.sd_history_ids = False
            partner.sd_recorded_contact_ids = False
            if not partner.id or not self.env.user.has_group(GROUP):
                continue
            if partner.commercial_partner_id.company_id and partner.commercial_partner_id.company_id != self.env.company:
                continue
            partner.sd_history_ids = self.env['mail.message'].search(
                partner._sd_hub_message_domain(), order='date desc, id desc', limit=100)
            partner.sd_recorded_contact_ids = self.env['sansha.crm.contact'].search([
                ('opportunity_id', 'in', partner._sd_hub_followups().ids)], limit=100)

    def action_sd_customer_history(self):
        return {'type': 'ir.actions.act_window', 'name': _('Customer Communication History'),
                'res_model': 'mail.message', 'view_mode': 'list,form',
                'views': [(self.env.ref('sansha_sales_development.view_sd_history_list').id, 'list'),
                          (self.env.ref('sansha_sales_development.view_sd_history_form').id, 'form')],
                'domain': list(self._sd_hub_message_domain()),
                'context': {'create': False, 'edit': False, 'delete': False}}

    def action_sd_opportunities(self):
        followups = self._sd_hub_followups()
        action = self.env['ir.actions.actions']._for_xml_id('sansha_sales_development.action_opportunities')
        action.update(domain=[('id', 'in', followups.ids)], context={})
        return action

    def action_sd_all_orders(self):
        company = self._sd_hub_company()
        members = self._sd_hub_members()
        return {'type': 'ir.actions.act_window', 'name': _('Customer Orders — All Dates'),
                'res_model': 'sale.order', 'view_mode': 'list,form',
                'domain': [('company_id', '=', company.id), ('partner_id.commercial_partner_id', 'in', members.ids)],
                'context': {'create': False}}

    def action_sd_customer_tasks(self):
        sources = self._sd_hub_sources()
        domain = Domain.OR([Domain([('res_model', '=', model), ('res_id', 'in', ids)])
                            for model, ids in sources.items() if ids])
        return {'type': 'ir.actions.act_window', 'name': _('Open Customer Tasks'),
                'res_model': 'mail.activity', 'view_mode': 'list,form', 'domain': list(domain),
                'context': {'create': False}}


class CustomerHistoryMessage(models.Model):
    _inherit = 'mail.message'

    def action_sd_open_source(self):
        self.ensure_one()
        if not self.env.user.has_group(GROUP):
            raise AccessError(_('Sansha CRM access is required.'))
        self.check_access('read')
        if not self.model or not self.res_id or self.model not in self.env:
            return False
        source = self.env[self.model].browse(self.res_id).exists()
        if not source:
            return False
        source.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': self.model,
                'res_id': source.id, 'view_mode': 'form', 'target': 'current'}
