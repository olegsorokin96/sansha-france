from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class CustomerType(models.Model):
    _name = 'sansha.customer.type'
    _description = 'Sales Development Customer Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    prefix = fields.Char(required=True, help='Customer reference prefix, for example W, S or C.')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    _prefix_unique = models.Constraint('UNIQUE(prefix)', 'The customer prefix must be unique.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('prefix'):
                vals['prefix'] = vals['prefix'].strip().upper()
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('prefix'):
            vals['prefix'] = vals['prefix'].strip().upper()
        return super().write(vals)

    @api.constrains('prefix')
    def _check_prefix(self):
        for rec in self:
            if not rec.prefix or not rec.prefix.isalnum():
                raise ValidationError(_('A prefix must contain only letters or digits.'))
