from odoo import fields, models, _
from odoo.exceptions import AccessError, UserError


class Assignment(models.TransientModel):
    _name = 'sansha.crm.assignment'
    _description = 'Assign or Transfer Sales Development Customers'

    opportunity_ids = fields.Many2many('sansha.crm.opportunity', required=True)
    user_id = fields.Many2one('res.users', string='New Employee', domain=[('share', '=', False)], help='Leave blank to remove ownership.')
    confirmed = fields.Boolean(string='Change the customer salesperson in all campaigns')

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group('sansha_sales_development.group_manager'):
            raise AccessError(_('Only a manager can assign customers.'))
        if not self.confirmed or not self.opportunity_ids:
            raise UserError(_('Select customers and confirm the ownership change.'))
        if self.user_id and not self.user_id.has_group('sansha_sales_development.group_user'):
            raise UserError(_('Grant the employee the Sales Development User role first.'))
        if self.user_id and any(c not in self.user_id.company_ids for c in self.opportunity_ids.company_id):
            raise UserError(_('The employee must have access to every selected company.'))
        (self.opportunity_ids.member_partner_ids | self.opportunity_ids.partner_id).write({'user_id': self.user_id.id or False})
        return {'type': 'ir.actions.act_window_close'}
