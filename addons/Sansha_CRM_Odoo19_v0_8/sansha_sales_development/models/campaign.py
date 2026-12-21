from collections import defaultdict
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from ..core import period_bounds, select_customer, account_key, merge_sales, classify
from .report_category import report_value

LANGUAGES = [('en', 'English'), ('es', 'Spanish'), ('de', 'German'), ('it', 'Italian'), ('fr', 'French')]
TEMPLATES = {
    'en': ('Sansha: {categories} for your organisation', 'Hello,\n\nWe would like to introduce our Sansha range: {categories}. Would you like us to send a selection of models, available sizes and colours, and current wholesale prices?\n\nWe can help you choose an assortment for your organisation and prepare a quotation.\n\nBest regards,\nSansha'),
    'es': ('Sansha: {categories} para su organización', 'Hola,\n\nNos gustaría presentarles nuestra gama Sansha: {categories}. ¿Les gustaría recibir una selección de modelos, las tallas y los colores disponibles y nuestros precios mayoristas actuales?\n\nPodemos ayudarles a seleccionar un surtido para su organización y preparar un presupuesto.\n\nUn cordial saludo,\nSansha'),
    'de': ('Sansha: {categories} für Ihre Organisation', 'Guten Tag,\n\nWir möchten Ihnen unser Sansha Sortiment vorstellen: {categories}. Möchten Sie eine Auswahl an Modellen, verfügbaren Größen und Farben sowie unsere aktuellen Großhandelspreise erhalten?\n\nGerne unterstützen wir Sie bei der Zusammenstellung eines Sortiments und erstellen Ihnen ein Angebot.\n\nMit freundlichen Grüßen\nSansha'),
    'it': ('Sansha: {categories} per la vostra organizzazione', 'Buongiorno,\n\nVorremmo presentarvi la nostra gamma Sansha: {categories}. Desiderate ricevere una selezione di modelli, le taglie e i colori disponibili e i prezzi all’ingrosso aggiornati?\n\nPossiamo aiutarvi a scegliere un assortimento e preparare un preventivo.\n\nCordiali saluti,\nSansha'),
    'fr': ('Sansha : {categories} pour votre organisation', 'Bonjour,\n\nNous souhaitons vous présenter notre gamme Sansha : {categories}. Souhaitez-vous recevoir une sélection de modèles, les tailles et coloris disponibles ainsi que nos tarifs professionnels actuels ?\n\nNous pouvons vous aider à composer un assortiment et vous préparer un devis.\n\nBien cordialement,\nSansha'),
}


NO_ORDER_TEMPLATES = {'en': ('Sansha — may we help with your next order?', 'Hello,\n\nWe would like to get in touch to ask whether you have any upcoming dancewear or dance shoe requirements. Would you like us to send our current catalogue and wholesale terms?\n\nWe can help you choose suitable products and prepare a quotation for your organisation. Please let us know what would be useful for you.\n\nBest regards,\nSansha'), 'es': ('Sansha — ¿podemos ayudarles con su próximo pedido?', 'Hola,\n\nNos gustaría ponernos en contacto con ustedes para conocer sus próximas necesidades de ropa y calzado de danza. ¿Les gustaría recibir nuestro catálogo actual y las condiciones para profesionales?\n\nPodemos ayudarles a seleccionar los productos adecuados y preparar un presupuesto para su organización. Quedamos a su disposición.\n\nUn cordial saludo,\nSansha'), 'de': ('Sansha — dürfen wir Sie bei Ihrer nächsten Bestellung unterstützen?', 'Guten Tag,\n\nwir möchten uns bei Ihnen nach Ihrem aktuellen Bedarf an Tanzbekleidung und Tanzschuhen erkundigen. Möchten Sie unseren aktuellen Katalog und unsere Konditionen für Geschäftskunden erhalten?\n\nGerne unterstützen wir Sie bei der Produktauswahl und erstellen ein Angebot für Ihre Organisation. Teilen Sie uns gerne mit, was Sie benötigen.\n\nMit freundlichen Grüßen\nSansha'), 'it': ('Sansha — possiamo aiutarvi con il vostro prossimo ordine?', 'Buongiorno,\n\nvorremmo contattarvi per conoscere le vostre prossime esigenze di abbigliamento e calzature da danza. Desiderate ricevere il nostro catalogo aggiornato e le condizioni per i clienti professionali?\n\nPossiamo aiutarvi a scegliere i prodotti adatti e preparare un preventivo per la vostra organizzazione. Restiamo a vostra disposizione.\n\nCordiali saluti,\nSansha'), 'fr': ('Sansha — pouvons-nous vous accompagner pour votre prochaine commande ?', 'Bonjour,\n\nNous souhaitons prendre contact avec vous pour connaître vos prochains besoins en vêtements et chaussures de danse. Souhaitez-vous recevoir notre catalogue actuel et nos conditions professionnelles ?\n\nNous pouvons vous aider à sélectionner les produits adaptés et vous préparer un devis. N’hésitez pas à nous faire part de vos besoins.\n\nBien cordialement,\nSansha')}


class Campaign(models.Model):
    _name = 'sansha.crm.campaign'
    _description = 'Sansha CRM Campaign'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc'
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    state = fields.Selection([('draft', 'Draft'), ('running', 'Running'), ('closed', 'Closed')], default='draft', required=True, tracking=True, copy=False)
    date_from = fields.Date(required=True, default=lambda self: date(fields.Date.today().year, 1, 1))
    date_to = fields.Date(required=True, default=fields.Date.today)
    timezone = fields.Char(required=True, default=lambda self: self.env.user.tz or 'UTC', help='Inclusive dates are interpreted in this timezone.')
    category_source = fields.Selection([('report', 'Product Classification (custom field)'), ('standard', 'Odoo Product Category')], required=True, default='report')
    report_field_id = fields.Many2one('ir.model.fields', ondelete='set null', string='Product Classification Field', default=lambda self: self._default_report_field(), domain="[('model', 'in', ['product.product', 'product.template']), ('ttype', 'in', ['char', 'selection', 'many2one']), ('store', '=', True)]")
    report_category_ids = fields.Many2many('sansha.report.category', string='Classification Values')
    exclude_unclassified = fields.Boolean(default=False, help='Legacy compatibility field. Blank classification values no longer exclude customer accounts, even if an old campaign saved this flag as true.')
    category_ids = fields.Many2many('product.category', string='Odoo Product Categories')
    include_children = fields.Boolean(default=True, string='Include Subcategories')
    selection_mode = fields.Selection([('none', 'Bought none of the selected categories'), ('missing', 'Missing at least one selected category')], required=True, default='none')
    activity_scope = fields.Selection([('active', 'Had other purchases'), ('inactive', 'No purchases in period'), ('all', 'Both groups')], default='active', required=True)
    customer_type_ids = fields.Many2many('sansha.customer.type', string='Customer Types')
    country_ids = fields.Many2many('res.country', string='Countries')
    salesperson_ids = fields.Many2many('res.users', string='Salespeople', domain=[('share', '=', False)])
    customer_ids = fields.Many2many('res.partner', string='Limit to Customers', groups='sansha_sales_development.group_manager', help='Empty means all eligible customer accounts. Uses commercial organisations, not delivery addresses.')
    include_unreferenced = fields.Boolean(default=False, help='Also include top-level contacts without a customer code or previous sales.')
    followup_days = fields.Integer(default=7)
    template_ids = fields.One2many('sansha.crm.template', 'campaign_id', string='Email Templates', copy=True, default=lambda self: [Command.create({'language': k, 'subject': v[0], 'body': v[1], 'inactive_subject': NO_ORDER_TEMPLATES[k][0], 'inactive_body': NO_ORDER_TEMPLATES[k][1]}) for k, v in TEMPLATES.items()])
    opportunity_ids = fields.One2many('sansha.crm.opportunity', 'campaign_id', copy=False)
    opportunity_count = fields.Integer(compute='_compute_count')
    generated_at = fields.Datetime(readonly=True, copy=False)
    last_refresh_at = fields.Datetime(readonly=True, copy=False)
    audience_note = fields.Text(readonly=True, copy=False)
    manager_note = fields.Text()

    @api.depends('opportunity_ids')
    def _compute_count(self):
        for rec in self:
            # Count only records the current viewer may read.
            rec.opportunity_count = self.env['sansha.crm.opportunity'].search_count([('campaign_id', '=', rec.id)])

    @api.constrains('date_from', 'date_to', 'timezone', 'followup_days', 'category_ids', 'category_source', 'report_field_id', 'report_category_ids')
    def _check_settings(self):
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_from > rec.date_to:
                raise ValidationError(_('The start date must not be after the end date.'))
            try:
                ZoneInfo(rec.timezone or 'UTC')
            except (ZoneInfoNotFoundError, ValueError):
                raise ValidationError(_('Enter a valid timezone, for example Europe/Paris.'))
            if rec.followup_days < 0:
                raise ValidationError(_('Follow-up days cannot be negative.'))
            if rec.activity_scope != 'inactive' and rec.report_field_id and (rec.report_field_id.sudo().model not in ('product.product', 'product.template') or rec.report_field_id.sudo().ttype not in ('char', 'selection', 'many2one') or not rec.report_field_id.sudo().store):
                raise ValidationError(_('Choose a stored product text, selection or many-to-one field.'))
            if rec.activity_scope != 'inactive' and rec.report_category_ids.filtered(lambda c: c.source_field_id != rec.report_field_id):
                raise ValidationError(_('Selected classification values must belong to the configured product field.'))

    def _manager(self):
        if not self.env.user.has_group('sansha_sales_development.group_manager'):
            raise AccessError(_('Only a Sales Development manager can run or configure a campaign.'))

    def write(self, vals):
        locked = {'company_id', 'date_from', 'date_to', 'timezone', 'category_ids', 'include_children', 'selection_mode', 'activity_scope', 'customer_type_ids', 'country_ids', 'salesperson_ids', 'customer_ids', 'include_unreferenced', 'category_source', 'report_field_id', 'report_category_ids'}
        if locked.intersection(vals) and any(c.generated_at for c in self):
            raise UserError(_('Audience settings are frozen after generation. Duplicate the campaign for a new selection; history is preserved.'))
        vals = dict(vals)
        if 'report_field_id' in vals and 'report_category_ids' not in vals and any(c.report_field_id.id != vals['report_field_id'] for c in self):
            vals['report_category_ids'] = [Command.clear()]
        result = super().write(vals)
        if {'report_field_id', 'category_source'}.intersection(vals):
            for field in self.filtered(lambda c:c.category_source == 'report').report_field_id:
                self._load_classification_values(field)
        return result

    def _customers(self):
        self.ensure_one()
        domain = [('parent_id', '=', False), '|', ('company_id', '=', False), ('company_id', '=', self.company_id.id)]
        return self.env['res.partner'].with_context(active_test=False).search(domain, order='id')

    def _group_allowed(self, partners, rules):
        if not any(p.active for p in partners):
            return False
        if self.customer_ids:
            selected_keys = {account_key(p.ref, p.id) for p in self.customer_ids.commercial_partner_id}
            if not any(account_key(p.ref, p.id) in selected_keys for p in partners):
                return False
        if self.country_ids and not (partners.country_id & self.country_ids):
            return False
        if self.salesperson_ids and not (partners.user_id & self.salesperson_ids):
            return False
        if self.customer_type_ids and not any(classify(p.ref, rules, p.sd_type_override_id.id) in self.customer_type_ids.ids for p in partners):
            return False
        return True

    @api.model
    def _default_report_field(self):
        found = self.env['ir.model.fields'].sudo().with_context(lang='en_US').search([
            ('model', 'in', ['product.product', 'product.template']),
            ('field_description', '=ilike', 'Report Category'),
            ('ttype', 'in', ['char', 'selection', 'many2one']), ('store', '=', True)])
        # Inherited template fields may appear on both product models. Prefer variant access.
        variants = found.filtered(lambda f: f.model == 'product.product')
        return variants.id if len(variants) == 1 else found.id if len(found) == 1 else False

    def _selected_categories(self):
        self.ensure_one()
        return self.report_category_ids if self.category_source == 'report' else self.category_ids

    @api.model
    def _load_classification_values(self, field):
        """Refresh reference catalog only, never products or campaign audience.

        Shared by onchange, persisted changes, generation and the refresh button.
        Keys are namespaced by source_field_id, so identical Family/Minor/Report
        labels never share an audience selection record.
        """
        self._manager()
        field = field.sudo()
        field.ensure_one()
        if (field.model not in ('product.product', 'product.template') or
            field.ttype not in ('char', 'selection', 'many2one') or not field.store):
            raise UserError(_('Choose a stored product text, selection or many-to-one classification field.'))
        Catalog = self.env['sansha.report.category']
        self.env.cr.execute('SELECT id FROM ir_model_fields WHERE id = %s FOR UPDATE', [field.id])
        existing = {category.key: category for category in Catalog.search([('source_field_id', '=', field.id)])}
        discovered = {}
        Product = self.env['product.product'].with_context(active_test=False)
        cursor = 0
        while True:
            batch = Product.search([('id', '>', cursor)], limit=2000, order='id')
            if not batch:
                break
            for product in batch:
                key, label = report_value(product, field)
                if key:
                    discovered.setdefault(key, label)
            cursor = batch[-1].id
        added = [{'source_field_id': field.id, 'key': key, 'name': label}
                 for key, label in discovered.items() if key not in existing]
        if added:
            Catalog.create(added)
        for key, label in discovered.items():
            if key in existing and existing[key].name != label:
                existing[key].name = label
        return len(added), len(discovered)

    @api.onchange('category_source', 'report_field_id')
    def _onchange_classification(self):
        for campaign in self:
            # Never change a generated campaign's frozen audience.
            if campaign.generated_at:
                continue
            if campaign.category_source == 'report':
                field = campaign.report_field_id
                campaign.report_category_ids = campaign.report_category_ids.filtered(lambda c: c.source_field_id == field)
                if field and campaign.env.user.has_group('sansha_sales_development.group_manager'):
                    _added, count = campaign._load_classification_values(field)
                    if not count:
                        return {'warning': {'title': _('No classification values found'),
                            'message': _('The selected product field has no non-empty values on readable products. Check product classification or choose the template/variant field actually populated.')}}

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        # Also works for imports/API callers without a browser onchange.
        for field in records.filtered(lambda c:c.category_source == 'report').report_field_id:
            self._load_classification_values(field)
        return records

    def action_load_report_categories(self):
        self.ensure_one()
        self._manager()
        if self.category_source != 'report' or not self.report_field_id:
            raise UserError(_('Select a product classification field: Report Category, Family, Minor Category or another supported field.'))
        added, total = self._load_classification_values(self.report_field_id)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': _('Classification values loaded'),
            'message': _('%(added)s new values added; %(total)s non-empty values found for %(field)s. Select the values for this campaign.',
                         added=added, total=total, field=self.report_field_id.sudo().field_description),
            'type': 'success' if total else 'warning', 'sticky': not bool(total)}}

    def _ensure_no_order_templates(self):
        for campaign in self:
            for template in campaign.template_ids:
                subject, body = NO_ORDER_TEMPLATES.get(template.language, NO_ORDER_TEMPLATES['en'])
                vals = {}
                if not template.inactive_subject:
                    vals['inactive_subject'] = subject
                if not template.inactive_body:
                    vals['inactive_body'] = body
                if vals:
                    template.write(vals)

    def _category_mapping(self):
        self.ensure_one()
        mapping = defaultdict(set)
        if self.activity_scope == 'inactive':
            return mapping
        if self.category_source == 'report':
            return {c.key: {c.id} for c in self.report_category_ids}
        Category = self.env['product.category']
        for root in self.category_ids:
            cats = Category.search([('id', 'child_of', root.id)]) if self.include_children else root
            for cat in cats:
                mapping[cat.id].add(root.id)
        return mapping

    def _scan(self, partners, start, end):
        """Company-scoped, batched scan of confirmed positive order lines.

        Each order is attributed to its commercial customer, including contact/address orders.
        No sudo: the manager must have appropriate Sales access to the selected company.
        """
        self.ensure_one()
        result = {p.id: {'has_sales': False, 'purchased': set(), 'last': False, 'unclassified': False} for p in partners}
        if not partners:
            return result
        if self.activity_scope == 'inactive':
            domain = [('company_id', '=', self.company_id.id), ('state', 'in', ['sale', 'done']),
                      ('date_order', '>=', start), ('date_order', '<', end),
                      ('partner_id.commercial_partner_id', 'in', partners.ids)]
            Order = self.env['sale.order'].with_company(self.company_id)
            cursor = 0
            while True:
                batch = Order.search(domain + [('id', '>', cursor)], order='id', limit=2000)
                if not batch:
                    break
                for order in batch:
                    row = result[order.partner_id.commercial_partner_id.id]
                    row['has_sales'] = True
                    row['last'] = max(row['last'], order.date_order) if row['last'] else order.date_order
                cursor = batch[-1].id
            return result
        category_map = self._category_mapping()
        domain = [('company_id', '=', self.company_id.id), ('state', 'in', ['sale', 'done']),
                  ('display_type', '=', False), ('is_downpayment', '=', False), ('product_id', '!=', False),
                  ('product_uom_qty', '>', 0), ('order_id.date_order', '>=', start), ('order_id.date_order', '<', end),
                  ('order_id.partner_id.commercial_partner_id', 'in', partners.ids)]
        Line = self.env['sale.order.line'].with_company(self.company_id)
        cursor = 0
        while True:
            batch = Line.search(domain + [('id', '>', cursor)], order='id', limit=2000)
            if not batch:
                break
            for line in batch:
                partner = line.order_id.partner_id.commercial_partner_id
                row = result[partner.id]
                row['has_sales'] = True
                if self.category_source == 'report':
                    key, label = report_value(line.product_id, self.report_field_id)
                    row['unclassified'] |= not bool(key)
                    row['purchased'].update(category_map.get(key, set()))
                else:
                    row['purchased'].update(category_map.get(line.product_id.categ_id.id, set()))
                dt = line.order_id.date_order
                row['last'] = max(row['last'], dt) if row['last'] else dt
            cursor = batch[-1].id
        return result

    def action_generate(self):
        self.ensure_one()
        self._manager()
        if self.state == 'closed':
            raise UserError(_('Duplicate a closed campaign to start a new one.'))
        # Repeated or concurrent clicks cannot duplicate customer/campaign pairs.
        # Database uniqueness is the final guard; the campaign lock serialises the generator.
        self.env.cr.execute('SELECT id FROM sansha_crm_campaign WHERE id = %s FOR UPDATE', [self.id])
        if self.activity_scope != 'inactive' and (not self._selected_categories() or (self.category_source == 'report' and not self.report_field_id)):
            raise UserError(_('Choose the category source and at least one matching category.'))
        if self.activity_scope == 'inactive':
            self._ensure_no_order_templates()
        start, end = period_bounds(self.date_from, self.date_to, self.timezone)
        partners = self._customers()
        existing = self.env['sansha.crm.opportunity'].search([('campaign_id', '=', self.id)])
        existing_by_key = {r.account_key: r for r in existing}
        groups = {}
        for partner in partners:
            key = account_key(partner.ref, partner.id)
            groups.setdefault(key, self.env['res.partner'])
            groups[key] |= partner
        type_rules = [(t.prefix, t.id) for t in self.env['sansha.customer.type'].search([])]
        groups = {key: members for key, members in groups.items() if self._group_allowed(members, type_rules)}
        selected_partners = self.env['res.partner'].with_context(active_test=False).browse(sorted({p.id for members in groups.values() for p in members}))
        results = self._scan(selected_partners, start, end)
        vals_list = []
        eligible_ids = set()
        for key, members in groups.items():
            partner = existing_by_key[key].partner_id if key in existing_by_key else members.filtered('active').sorted('id')[0]
            data = merge_sales(results[p.id] for p in members)
            if not self.include_unreferenced and not data['has_sales'] and not any((p.ref or '').strip() or p.customer_rank > 0 for p in members):
                continue
            eligible, missing = select_customer(self._selected_categories().ids, data['purchased'], data['has_sales'], self.selection_mode, self.activity_scope)
            # Blank classifications do not match a selected value and never
            # exclude the customer. Known purchases still control eligibility.
            if not eligible:
                continue
            eligible_ids.add(key)
            missing_field = 'missing_report_category_ids' if self.category_source == 'report' else 'missing_category_ids'
            values = {'member_partner_ids': [Command.set(members.ids)], missing_field: [Command.set(sorted(missing))], 'has_other_sales': data['has_sales'], 'last_purchase_at': data['last'], 'eligible': True}
            if self.activity_scope == 'inactive':
                values.update(missing_category_ids=[Command.clear()], missing_report_category_ids=[Command.clear()])
            if key in existing_by_key:
                # Preserve status, dates, notes, employee and edited email draft.
                existing_by_key[key].write(values)
            else:
                vals_list.append(dict(values, campaign_id=self.id, partner_id=partner.id, account_key=key))
        if vals_list:
            self.env['sansha.crm.opportunity'].create(vals_list)
        existing.filtered(lambda r: r.account_key not in eligible_ids).write({'eligible': False})
        unknown_codes = sum(any(results[p.id]['unclassified'] for p in members) for members in groups.values())
        audience_note = _('Checked %(checked)s distinct customer codes/accounts; %(eligible)s eligible. Positive confirmed order lines; no quotations, cancellations or down payments. Returns and POS are not included. Blank classification values do not exclude customers. Customer codes/accounts with unclassified purchased products: %(unknown)s (informational only).', checked=len(groups), eligible=len(eligible_ids), unknown=unknown_codes)
        if self.activity_scope == 'inactive':
            audience_note = _('Checked %(checked)s distinct customer codes/accounts; %(eligible)s had no confirmed Sales Orders in the selected period. Categories are not used. Quotations, cancelled orders and POS are not included.', checked=len(groups), eligible=len(eligible_ids))
        self.write({'state': 'running', 'generated_at': fields.Datetime.now(), 'audience_note': audience_note})
        self.opportunity_ids._sync_activity()
        self.message_post(body=_('Audience calculated. Eligible customer accounts: %s', len(eligible_ids)), subtype_xmlid='mail.mt_note')
        return self.action_opportunities()

    def action_opportunities(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('sansha_sales_development.action_opportunities')
        action.update(domain=[('campaign_id', '=', self.id)], context={'default_campaign_id': self.id, 'search_default_eligible': int(self.state != 'closed')})
        return action

    def unlink(self):
        self._manager()
        self.check_access('unlink')
        # ORM cleanup is intentional: source contacts and orders are not unlinked.
        followups = self.env['sansha.crm.opportunity'].search([('campaign_id', 'in', self.ids)])
        followups.unlink()
        return super().unlink()

    def action_delete(self):
        self.unlink()
        return self.env['ir.actions.actions']._for_xml_id('sansha_sales_development.action_campaigns')

    def action_close(self):
        self._manager()
        self.write({'state': 'closed'})
        self.opportunity_ids._sync_activity()

    def action_check_purchases(self):
        self._manager()
        for campaign in self:
            records = self.env['sansha.crm.opportunity'].search([('campaign_id', '=', campaign.id), ('purchase_detected', '=', False)])
            records._check_new_purchases()
            campaign.last_refresh_at = fields.Datetime.now()
        return True


class CampaignTemplate(models.Model):
    _name = 'sansha.crm.template'
    _description = 'Campaign Language Template'
    _check_company_auto = True
    _order = 'language'

    campaign_id = fields.Many2one('sansha.crm.campaign', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='campaign_id.company_id', store=True, index=True)
    language = fields.Selection(LANGUAGES, required=True)
    subject = fields.Char(required=True)
    body = fields.Text(required=True, help='Use {categories} and {customer}. No expressions or code are evaluated.')
    inactive_subject = fields.Char(string='No-order Email Subject')
    inactive_body = fields.Text(string='No-order Email Draft', help='General outreach for customers without confirmed orders. Optional placeholder: {customer}.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            subject, body = NO_ORDER_TEMPLATES.get(vals.get('language'), NO_ORDER_TEMPLATES['en'])
            vals.setdefault('inactive_subject', subject)
            vals.setdefault('inactive_body', body)
        return super().create(vals_list)

    _language_unique = models.Constraint('UNIQUE(campaign_id, language)', 'Only one template per language and campaign is allowed.')
