from odoo import fields, models, _
from ..core import normalise_report_text
from odoo.exceptions import UserError


def report_value(product, field):
    """Return a stable category key and display label; never execute user expressions."""
    # Elevate metadata only; product values retain the caller permissions.
    field = field.sudo()
    record = product.product_tmpl_id if field.model == 'product.template' else product
    value = record[field.name]
    if not value:
        return None, None
    if field.ttype == 'many2one':
        return 'relation:%s:%s' % (field.relation, value.id), value.display_name
    if field.ttype == 'selection':
        selection = dict(record._fields[field.name]._description_selection(record.env))
        return 'selection:' + str(value), selection.get(value, str(value))
    return normalise_report_text(value)


class ReportCategory(models.Model):
    _name = 'sansha.report.category'
    _description = 'Product Classification Value'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    # Preserve historical category labels if the originating custom product field is removed.
    source_field_id = fields.Many2one('ir.model.fields', ondelete='set null')
    key = fields.Char(required=True, index=True)
    _key_unique = models.Constraint('UNIQUE(source_field_id, key)', 'This report category already exists for the selected field.')
