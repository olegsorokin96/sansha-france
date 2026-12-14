import base64
from collections import defaultdict
from datetime import datetime, time, timedelta
from dateutil.relativedelta import relativedelta
import pytz

from odoo import api, fields, models, Command, _
from odoo.exceptions import ValidationError
from .calculation import calculate
from .category_mapping import pick_field


class InventoryPlan(models.Model):
    _name = 'sansha.inventory.plan'
    _description = 'Sansha Inventory Plan'
    _order = 'create_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(required=True, default='New Inventory Plan')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    company_logo = fields.Binary(related='company_id.logo')
    warehouse_id = fields.Many2one('stock.warehouse', required=True, check_company=True,
        default=lambda self: self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1))
    analysis_start = fields.Date(required=True, default=lambda self: fields.Date.context_today(self) - timedelta(days=90))
    analysis_end = fields.Date(required=True, default=lambda self: fields.Date.context_today(self) - timedelta(days=1))
    planning_start = fields.Date(readonly=True)
    horizon = fields.Selection([('30', '30 days'), ('60', '60 days'), ('90', '90 days'),
        ('3m', '3 months'), ('6m', '6 months'), ('9m', '9 months'), ('12m', '1 year'),
        ('days', 'Custom number of days'), ('date', 'Choose end date')], default='6m', required=True)
    custom_days = fields.Integer(default=120)
    forecast_until = fields.Date(required=True, default=lambda self: fields.Date.context_today(self) + relativedelta(months=6))
    stock_basis = fields.Selection([('onhand', 'On Hand'), ('incoming', 'On Hand + Incoming'),
        ('forecast', 'Forecasted (consume confirmed outgoing first)')], default='forecast', required=True)
    include_archived = fields.Boolean(string='Include archived SKUs', default=True)
    analyzed_sku_count = fields.Integer(string='Analyzed SKUs', readonly=True, copy=False)
    category_id = fields.Many2one('product.category')
    product_ids = fields.Many2many('product.product', string='Specific SKUs', domain="[('is_storable', '=', True)]")
    line_ids = fields.One2many('sansha.inventory.plan.line', 'plan_id', copy=False)
    calculated_at = fields.Datetime(readonly=True, copy=False)
    calculated_by = fields.Many2one('res.users', readonly=True, copy=False)
    state = fields.Selection([('draft', 'Draft'), ('calculated', 'Calculated')], default='draft', readonly=True, copy=False)
    currency_id = fields.Many2one(related='company_id.currency_id')
    purchase_estimate = fields.Monetary(compute='_compute_totals', currency_field='currency_id', string='Estimated purchase cost')
    excess_value = fields.Monetary(compute='_compute_totals', currency_field='currency_id')
    discount_20_cover = fields.Integer(default=180, string='20%: minimum cover days')
    discount_30_cover = fields.Integer(default=270, string='30%: minimum cover days')
    discount_50_cover = fields.Integer(default=365, string='50%: minimum cover days')
    no_sales_discount = fields.Selection([('0', 'Review only'), ('20', '20%'), ('30', '30%'), ('50', '50%')], default='0', required=True)

    family_field_id = fields.Many2one('ir.model.fields', string='Family source field',
        domain="[('model', 'in', ['product.product', 'product.template', 'product.category']), ('ttype', 'in', ['char', 'selection', 'many2one', 'many2many'])]", ondelete='set null')
    report_category_field_id = fields.Many2one('ir.model.fields', string='Report Category source field',
        domain="[('model', 'in', ['product.product', 'product.template', 'product.category']), ('ttype', 'in', ['char', 'selection', 'many2one', 'many2many'])]", ondelete='set null')
    minor_category_field_id = fields.Many2one('ir.model.fields', string='Minor Category source field',
        domain="[('model', 'in', ['product.product', 'product.template', 'product.category']), ('ttype', 'in', ['char', 'selection', 'many2one', 'many2many'])]", ondelete='set null')
    export_file = fields.Binary(attachment=False, readonly=True, copy=False)
    export_filename = fields.Char(readonly=True, copy=False)

    @api.constrains('family_field_id', 'report_category_field_id', 'minor_category_field_id')
    def _check_mapping(self):
        for plan in self:
            for source in (plan.family_field_id, plan.report_category_field_id, plan.minor_category_field_id):
                if source and (source.model not in ('product.product', 'product.template', 'product.category') or
                               source.ttype not in ('char', 'selection', 'many2one', 'many2many')):
                    raise ValidationError(_('Category sources must be text, selection or relation fields on products or product categories.'))

    def _category_label(self, product, source):
        if not source:
            return ''
        record = {'product.product': product, 'product.template': product.product_tmpl_id,
                  'product.category': product.categ_id}[source.model]
        if not record:
            return ''
        # Normal ORM reads preserve field groups and record access; never sudo custom data.
        value = record[source.name]
        if source.ttype in ('many2one', 'many2many'):
            return ', '.join(value.mapped('display_name'))
        if source.ttype == 'selection':
            return dict(record._fields[source.name]._description_selection(self.env)).get(value, value) or ''
        return value or ''

    def _ensure_category_mapping(self):
        self.ensure_one()
        purposes = ('family', 'report_category', 'minor_category')
        missing = [key for key in purposes if not self[key + '_field_id']]
        if not missing:
            return
        available = self.env['ir.model.fields'].with_context(lang='en_US').search([
            ('model', 'in', ['product.product', 'product.template', 'product.category']),
            ('ttype', 'in', ['char', 'selection', 'many2one', 'many2many'])])
        candidates = [dict(id=f.id, name=f.name, label=f.field_description, model=f.model) for f in available]
        mapping = {}
        errors = []
        for purpose in missing:
            chosen, ambiguous = pick_field(candidates, purpose)
            if chosen:
                mapping[purpose + '_field_id'] = chosen['id']
            else:
                label = purpose.replace('_', ' ').title()
                details = ', '.join('%s.%s' % (f['model'], f['name']) for f in ambiguous)
                errors.append('%s: %s' % (label, details or 'no matching existing field found'))
        if errors:
            raise ValidationError(_('Please choose the existing source fields in Category Mapping. '
                'Automatic detection could not resolve:\n%s') % '\n'.join(errors))
        # Categories do not alter quantities. Preserve the calculated plan and factory edits.
        super(InventoryPlan, self).write(mapping)

    def _refresh_category_values(self):
        self.ensure_one()
        self._ensure_category_mapping()
        lines = self.line_ids
        products = lines.product_id.with_company(self.company_id)
        labels = {product.id: (
            self._category_label(product, self.family_field_id),
            self._category_label(product, self.report_category_field_id),
            self._category_label(product, self.minor_category_field_id),
        ) for product in products}
        grouped = defaultdict(list)
        for line in lines:
            values = labels[line.product_id.id]
            if values != (line.family or '', line.report_category or '', line.minor_category or ''):
                grouped[values].append(line.id)
        for (family, report, minor), ids in grouped.items():
            self.env['sansha.inventory.plan.line'].browse(ids).write({
                'family': family, 'report_category': report, 'minor_category': minor})

    def action_refresh_categories(self):
        for plan in self:
            plan._refresh_category_values()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_view_results(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Planning Results'),
                'res_model': 'sansha.inventory.plan.line', 'view_mode': 'list,form',
                'domain': [('plan_id', '=', self.id)],
                'context': {'default_plan_id': self.id},
                'search_view_id': self.env.ref('sansha_inventory_planner.view_plan_line_search').id}

    def _export_rows(self):
        self.ensure_one()
        return [dict(sku=line.sku or '', product=line.variant_name or '',
                     family=line.family or '', report_category=line.report_category or '',
                     minor_category=line.minor_category or '', archived='Yes' if line.is_archived else 'No', cost=line.unit_cost, price=line.sale_price,
                     sold=line.sold_qty, on_hand=line.on_hand, incoming=line.incoming_qty,
                     outgoing=line.outgoing_qty, forecasted=line.forecasted_qty, demand=line.demand_qty,
                     to_order=line.to_order, factory_qty=line.factory_qty, excess=line.excess_qty,
                     discount=line.discount_pct, unit=line.uom_id.display_name,
                     note=line.factory_note or '',
                     status=dict(line._fields['status']._description_selection(self.env)).get(line.status, ''))
                for line in self.line_ids]

    def _download_excel(self, factory_only=False):
        self.ensure_one()
        if self.state != 'calculated':
            raise ValidationError(_('Calculate the plan again before exporting.'))
        if not self.line_ids:
            raise ValidationError(_('There are no result lines to export.'))
        self._refresh_category_values()
        from .excel_export import build_workbook
        metadata = {'Plan': self.name, 'Company': self.company_id.display_name,
                    'Warehouse': self.warehouse_id.display_name, 'Currency': self.currency_id.name,
                    'Include archived SKUs': 'Yes' if self.include_archived else 'No',
                    'Analyzed SKUs': str(self.analyzed_sku_count),
                    'Sales history from': str(self.analysis_start), 'Sales history through': str(self.analysis_end),
                    'Planning start': str(self.planning_start), 'Forecast end (exclusive)': str(self.forecast_until),
                    'Stock basis': dict(self._fields['stock_basis']._description_selection(self.env))[self.stock_basis],
                    'Calculated at (UTC)': str(self.calculated_at),
                    'Family source': self.family_field_id.name or 'Not configured',
                    'Report Category source': self.report_category_field_id.name or 'Not configured',
                    'Minor Category source': self.minor_category_field_id.name or 'Not configured'}
        rows = self._export_rows()
        if factory_only and not any(row['factory_qty'] > 0 for row in rows):
            raise ValidationError(_('No positive factory order quantities.'))
        content = build_workbook(rows, metadata, factory_only=factory_only)
        filename = 'Sansha_%s_%s.xlsx' % ('Factory_Order' if factory_only else 'Inventory_Plan', self.id)
        self.write({'export_file': base64.b64encode(content), 'export_filename': filename})
        return {'type': 'ir.actions.act_url', 'target': 'self',
                'url': '/web/content/sansha.inventory.plan/%s/export_file/%s?download=true' % (self.id, filename)}

    def action_export_excel(self):
        return self._download_excel()

    def action_export_factory(self):
        return self._download_excel(factory_only=True)

    @api.depends('line_ids.to_order', 'line_ids.unit_cost', 'line_ids.excess_qty')
    def _compute_totals(self):
        for plan in self:
            plan.purchase_estimate = sum(l.to_order * l.unit_cost for l in plan.line_ids)
            plan.excess_value = sum(l.excess_qty * l.unit_cost for l in plan.line_ids)

    @api.onchange('horizon', 'custom_days')
    def _onchange_horizon(self):
        for plan in self:
            if plan.horizon != 'date':
                plan.forecast_until = plan._target_date(fields.Date.context_today(plan))

    def _target_date(self, today):
        self.ensure_one()
        if self.horizon == 'date':
            return self.forecast_until
        if self.horizon.endswith('m'):
            return today + relativedelta(months=int(self.horizon[:-1]))
        return today + timedelta(days=self.custom_days if self.horizon == 'days' else int(self.horizon))

    @api.constrains('analysis_start', 'analysis_end', 'custom_days', 'discount_20_cover', 'discount_30_cover', 'discount_50_cover')
    def _check_settings(self):
        for plan in self:
            if plan.analysis_start > plan.analysis_end:
                raise ValidationError(_('Analysis start must not be after analysis end.'))
            if plan.custom_days < 1:
                raise ValidationError(_('Custom days must be positive.'))
            if not 0 < plan.discount_20_cover < plan.discount_30_cover < plan.discount_50_cover:
                raise ValidationError(_('Discount cover thresholds must be positive and increasing.'))

    def write(self, vals):
        # Never leave previous results labelled current after changing parameters.
        inputs = {'company_id', 'warehouse_id', 'analysis_start', 'analysis_end', 'horizon',
                  'custom_days', 'forecast_until', 'stock_basis', 'category_id', 'product_ids', 'include_archived',
                  'discount_20_cover', 'discount_30_cover', 'discount_50_cover', 'no_sales_discount',
                  }
        if inputs.intersection(vals) and 'line_ids' not in vals:
            vals = dict(vals, state='draft')
        return super().write(vals)

    def _utc_boundary(self, day):
        zone = pytz.timezone(self.env.user.tz or 'UTC')
        return zone.localize(datetime.combine(day, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)

    def action_calculate(self):
        for plan in self:
            plan._ensure_category_mapping()
            today = fields.Date.context_today(plan)
            target = plan._target_date(today)
            if target <= today:
                raise ValidationError(_('Forecast end date must be after today.'))
            if plan.analysis_end >= today:
                raise ValidationError(_('Use completed days for historical sales (end date before today).'))
            domain = [('is_storable', '=', True), '|', ('company_id', '=', False), ('company_id', '=', plan.company_id.id)]
            if plan.product_ids:
                domain.append(('id', 'in', plan.product_ids.ids))
            if plan.category_id:
                domain.append(('categ_id', 'child_of', plan.category_id.id))
            products = self.env['product.product'].with_company(plan.company_id).with_context(active_test=not plan.include_archived).search(domain)
            locations = self.env['stock.location'].search([('id', 'child_of', plan.warehouse_id.view_location_id.id)])
            location_ids = set(locations.ids)
            # Completed customer deliveries minus customer returns. Include POS deliveries;
            # count only customer boundary moves so multi-step routes are not counted twice.
            moves = self.env['stock.move'].search([
                ('company_id', '=', plan.company_id.id), ('product_id', 'in', products.ids),
                ('state', '=', 'done'), ('date', '>=', plan._utc_boundary(plan.analysis_start)),
                ('date', '<', plan._utc_boundary(plan.analysis_end + timedelta(days=1))),
                '|', '&', ('location_id', 'in', locations.ids), ('location_dest_id.usage', '=', 'customer'),
                '&', ('location_id.usage', '=', 'customer'), ('location_dest_id', 'in', locations.ids)])
            sold = defaultdict(float)
            for move in moves:
                quantity = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id, round=False)
                sold[move.product_id.id] += quantity if move.location_id.id in location_ids else -quantity
            # Odoo quantities scoped by warehouse, company and target date. Open overdue
            # moves are included too; draft/cancelled documents are excluded by Odoo.
            scoped = products.with_context(allowed_company_ids=[plan.company_id.id],
                location=plan.warehouse_id.view_location_id.id,
                to_date=plan._utc_boundary(target) - timedelta(microseconds=1))
            history_days = (plan.analysis_end - plan.analysis_start).days + 1
            horizon_days = (target - today).days
            commands = [Command.clear()]
            for product in scoped:
                net_sold = sold[product.id]
                onhand, incoming, outgoing = product.qty_available, product.incoming_qty, product.outgoing_qty
                result = calculate(net_sold, history_days, horizon_days, onhand,
                                   incoming, outgoing, plan.stock_basis, product.uom_id.rounding)
                discount = 0
                status = 'order' if result['order'] else 'balanced'
                if not result['order'] and result['excess'] > 0:
                    status = 'excess'
                    if net_sold <= 0:
                        status = 'no_sales'
                        discount = int(plan.no_sales_discount)
                    elif result['cover'] >= plan.discount_50_cover:
                        discount = 50
                    elif result['cover'] >= plan.discount_30_cover:
                        discount = 30
                    elif result['cover'] >= plan.discount_20_cover:
                        discount = 20
                commands.append(Command.create({
                    'product_id': product.id, 'sold_qty': net_sold,
                    'product_name': product.display_name,
                    'is_archived': not product.active,
                    'sale_price': product.lst_price,
                    'family': plan._category_label(product, plan.family_field_id),
                    'report_category': plan._category_label(product, plan.report_category_field_id),
                    'minor_category': plan._category_label(product, plan.minor_category_field_id),
                    'factory_qty': result['order'],
                    'daily_sales': result['daily'], 'on_hand': onhand,
                    'incoming_qty': incoming, 'outgoing_qty': outgoing,
                    'forecasted_qty': result['forecasted'], 'demand_qty': result['demand'],
                    'to_order': result['order'], 'excess_qty': result['excess'],
                    'cover_days': result['cover'], 'status': status,
                    'discount_pct': discount, 'unit_cost': product.standard_price,
                }))
            plan.write({'line_ids': commands, 'forecast_until': target, 'planning_start': today,
                        'state': 'calculated', 'analyzed_sku_count': len(products), 'calculated_at': fields.Datetime.now(),
                        'calculated_by': self.env.uid})
        return True


class InventoryPlanLine(models.Model):
    _name = 'sansha.inventory.plan.line'
    _description = 'Inventory Planning Result'
    _order = 'to_order desc, excess_qty desc, id'
    _check_company_auto = True

    plan_id = fields.Many2one('sansha.inventory.plan', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    product_id = fields.Many2one('product.product', required=True, check_company=True)
    sku = fields.Char(related='product_id.default_code', string='SKU')
    uom_id = fields.Many2one(related='product_id.uom_id')
    is_archived = fields.Boolean(string='Archived SKU')
    variant_name = fields.Char(related='product_id.name', string='Name', readonly=True)
    product_name = fields.Char(string='Product name at calculation')
    family = fields.Char()
    report_category = fields.Char()
    minor_category = fields.Char()
    sale_price = fields.Float(string='Price', digits='Product Price', help='Product sales price including variant extras; not a customer pricelist price.')
    factory_qty = fields.Float(string='Factory order qty', digits='Product Unit', help='Editable draft quantity. Recalculation resets this to To order.')
    factory_note = fields.Char(string='Factory note')

    @api.constrains('factory_qty')
    def _check_factory_qty(self):
        for line in self:
            if line.factory_qty < 0:
                raise ValidationError(_('Factory order quantity cannot be negative.'))

    sold_qty = fields.Float(string='Net sold', digits='Product Unit')
    daily_sales = fields.Float(digits=(16, 4))
    on_hand = fields.Float(digits='Product Unit')
    incoming_qty = fields.Float(string='Incoming', digits='Product Unit')
    outgoing_qty = fields.Float(string='Outgoing', digits='Product Unit')
    forecasted_qty = fields.Float(string='Forecasted', digits='Product Unit')
    demand_qty = fields.Float(string='Expected demand', digits='Product Unit')
    to_order = fields.Float(string='To order', digits='Product Unit')
    excess_qty = fields.Float(string='Projected excess', digits='Product Unit')
    cover_days = fields.Float(string='On-hand cover (days)', digits=(16, 1))
    unit_cost = fields.Float(string='Unit cost estimate', digits='Product Price')
    discount_pct = fields.Float(string='Suggested discount (%)')
    status = fields.Selection([('order', 'Order required'), ('balanced', 'Covered'),
        ('excess', 'Projected excess'), ('no_sales', 'No positive net sales — review')])
