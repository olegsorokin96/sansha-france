from odoo import api, fields, models


class CampaignMetadataLabels(models.Model):
    _inherit = 'sansha.crm.campaign'

    report_field_label = fields.Char(compute='_compute_metadata_labels', compute_sudo=False)
    report_field_key = fields.Integer(compute='_compute_metadata_labels', compute_sudo=False)
    purchase_family_field_label = fields.Char(compute='_compute_metadata_labels', compute_sudo=False)

    @api.depends('report_field_id', 'purchase_family_field_id')
    def _compute_metadata_labels(self):
        for rec in self:
            # Only configuration descriptions are elevated, never campaign data.
            rec.report_field_key = rec.report_field_id.id or 0
            rec.report_field_label = rec.report_field_id.sudo().field_description or ''
            rec.purchase_family_field_label = rec.purchase_family_field_id.sudo().field_description or ''
