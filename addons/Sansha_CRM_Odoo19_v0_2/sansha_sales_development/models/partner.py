from odoo import api, fields, models, _
from odoo.exceptions import AccessError
from ..core import classify


class ResPartner(models.Model):
    _inherit = 'res.partner'

    sd_type_override_id = fields.Many2one('sansha.customer.type', string='Customer Type Override')
    sd_customer_type_id = fields.Many2one('sansha.customer.type', compute='_compute_sd_type', string='Development Customer Type')

    @api.depends('ref', 'sd_type_override_id')
    def _compute_sd_type(self):
        rules = [(t.prefix, t.id) for t in self.env['sansha.customer.type'].search([])]
        for partner in self:
            partner.sd_customer_type_id = classify(partner.ref, rules, partner.sd_type_override_id.id)

    def write(self, vals):
        sd_user = self.env.user.has_group('sansha_sales_development.group_user')
        manager = self.env.user.has_group('sansha_sales_development.group_manager')
        if 'sd_type_override_id' in vals and not manager:
            raise AccessError(_('Only a Sales Development manager can override customer types.'))
        if 'user_id' in vals and sd_user and not manager:
            raise AccessError(_('Ask a Sales Development manager to transfer customer ownership.'))
        old = {p.id: p.user_id.display_name or _('Unassigned') for p in self} if 'user_id' in vals else {}
        result = super().write(vals)
        if old and manager:
            records = self.env['sansha.crm.opportunity'].search([
                '|', ('partner_id', 'in', self.ids), ('member_partner_ids', 'in', self.ids)])
            for record in records:
                before = ', '.join(sorted(set(old[p.id] for p in (record.member_partner_ids | record.partner_id) if p.id in old)))
                record.message_post(body=_('Customer ownership updated from %(old)s to %(new)s. All source records and campaign history remain.', old=before, new=record.user_id.display_name or _('Unassigned')), subtype_xmlid='mail.mt_note')
            records._sync_activity()
        return result

    def action_sd_opportunities(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('sansha_sales_development.action_opportunities')
        partner = self.commercial_partner_id
        key = 'code:' + partner.ref.strip().upper() if partner.ref and partner.ref.strip() else 'partner:' + str(partner.id)
        action['domain'] = [('account_key', '=', key)]
        action['context'] = {}
        return action
