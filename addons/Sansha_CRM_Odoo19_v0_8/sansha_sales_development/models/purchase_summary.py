from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from ..work_core import purchase_breakdown, purchase_model_identity
from .report_category import report_value


class CampaignSummary(models.Model):
    _inherit = 'sansha.crm.campaign'

    purchase_family_field_id = fields.Many2one('ir.model.fields',ondelete='set null',
        string='Model Family Field (Purchase Summary)',default=lambda self:self._default_family_field(),
        domain="[('model','in',['product.product','product.template']),('ttype','in',['char','selection','many2one']),('store','=',True)]",
        help='Family defines the model for quantity totals, independently of the campaign classification filter.')

    @api.model
    def _default_family_field(self):
        candidates=self.env['ir.model.fields'].sudo().with_context(lang='en_US').search([
            ('model','in',['product.product','product.template']),('field_description','=ilike','Family'),
            ('ttype','in',['char','selection','many2one']),('store','=',True)])
        variants=candidates.filtered(lambda field:field.model=='product.product')
        return variants.id if len(variants)==1 else candidates.id if len(candidates)==1 else False

    @api.constrains('purchase_family_field_id')
    def _check_summary_family(self):
        for rec in self:
            field=rec.purchase_family_field_id.sudo()
            if field and (field.model not in ('product.product','product.template') or field.ttype not in ('char','selection','many2one') or not field.store):
                raise ValidationError(_('Choose a stored product Family text, selection or many-to-one field.'))


class OpportunitySummary(models.Model):
    _inherit = 'sansha.crm.opportunity'

    def _build_purchase_overview(self,confirmed):
        self.ensure_one()
        lines=confirmed.order_line.filtered(lambda line:not line.display_type and not line.is_downpayment and line.product_uom_qty>0)
        family_field=self.campaign_id.purchase_family_field_id.sudo() or self.campaign_id._default_family_field()
        if isinstance(family_field,int):
            family_field=self.env['ir.model.fields'].sudo().browse(family_field)
        model_rows,classification_rows=[],[]
        for line in lines:
            product=line.product_id
            family_key,family_label=report_value(product,family_field) if product and family_field else (None,None)
            template=product.product_tmpl_id
            group,label=purchase_model_identity(family_field.id if family_field else False,family_key,family_label,
                template.id,template.name,line.id,line.name)
            common={'uom_id':line.product_uom_id.id,'uom_label':line.product_uom_id.display_name,'quantity':line.product_uom_qty}
            model_rows.append(dict(common,category_id=group,category_label=label))
            if self.campaign_id.category_source=='report' and self.campaign_id.report_field_id and product:
                category_key,category_label=report_value(product,self.campaign_id.report_field_id)
            elif self.campaign_id.category_source=='standard':
                category_key,category_label=str(product.categ_id.id) if product.categ_id else None,product.categ_id.display_name
            else:
                category_key,category_label=None,None
            classification_rows.append(dict(common,category_id='classification:'+str(category_key) if category_key else 'unclassified',
                category_label=category_label or _('Unclassified category')))
        def table(rows,title):
            body=Markup('').join(Markup('<tr><td>{}</td><td class="text-end">{}</td><td>{}</td></tr>').format(name,qty,unit)
                for name,qty,unit in purchase_breakdown(rows))
            if not body:
                return Markup('<h4>{}</h4><p>{}</p>').format(title,_('No confirmed product purchases available.'))
            return Markup('<h4>{}</h4><table class="table table-sm"><thead><tr><th>{}</th><th class="text-end">{}</th><th>{}</th></tr></thead><tbody>{}</tbody></table>').format(
                title,_('Model / classification'),_('Quantity'),_('Unit'),body)
        classification_label=(self.campaign_id.report_field_id.sudo().field_description if self.campaign_id.category_source=='report' else _('Odoo Product Category')) or _('No classification selected')
        field_label=family_field.field_description if family_field else _('Not configured; product names used as fallback')
        return Markup('<p>{}</p><p><b>{}</b> {}</p>{}{}<p class="text-muted">{}</p>').format(
            _('All dates; confirmed Sales Orders only. Amount totals include taxes. Cancellations, returns and POS are excluded; existing Sales permissions apply.'),
            _('Models grouped by:'),field_label,table(model_rows,_('Purchased Models — Family')),
            table(classification_rows,_('Purchased Classification Values — %s',classification_label)),
            _('Variants sharing a Family are combined. Different units remain separate. Empty Family values use the product template/name without guessing a model. Quantities are order quantities, not proof of delivery.'))
