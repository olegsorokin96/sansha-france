# -*- coding: utf-8 -*-
# See LICENSE file for full copyright and licensing details.
"""For Odoo Magento2 Connector Module"""
from odoo import models, fields, api, _
from datetime import datetime
MAGENTO_DATETIME_FORMAT = '%Y-%m-%d %H:%M:%S'
import json
from .order_amounts import line_amounts, monetary_values, priced_item

class SaleOrderLine(models.Model):
    """
    Describes Sale order line
    """
    _inherit = 'sale.order.line'

    magento_sale_order_line_ref = fields.Char(
        string="Magento Sale Order Line Reference",
        help="Magento Sale Order Line Reference"
    )

    def create_order_line(self, item, instance, log_line, line_id):
        order_lines = item.get('items')
        rounding = bool(instance.magento_tax_rounding_method == 'round_per_line')
        for line in order_lines:
            if line.get('product_type') in ['configurable', 'bundle']:
                continue
            product = line.get('line_product')
            price = self.__find_order_item_price(item, line, instance)
            customer_option = self.__get_custom_option(item, line)
            line_vals = self.with_context(custom_options=customer_option).prepare_order_line_vals(
                item, line, product, price, instance)
            order_line = self.create(line_vals)
            self._magento_apply_line_pricing(item, line, order_line, instance)
            order_line.with_context(round=rounding)._compute_amount()
            self.__create_line_desc_note(customer_option, item.get('sale_order_id'))
        return True

    def __find_order_item_price(self, item, order_line, instance):
        # Preliminary value; after Odoo creates the line use the actual mapped taxes.
        price, _, _ = line_amounts(
            priced_item(item, order_line), order_line.get('qty_ordered', 1),
            instance.is_order_base_currency,
            item.get('website').tax_calculation_method == 'including_tax')
        return price

    def _magento_apply_line_pricing(self, item, line, order_line, instance):
        source = priced_item(item, line)
        # Odoo may use a tax mapped by its fiscal position instead of Magento's
        # website price setting. Do not feed TTC into an HT sale order line.
        tax_included = bool(order_line.tax_ids) and all(order_line.tax_ids.mapped('price_include'))
        price, discount, allocated = line_amounts(
            source, order_line.product_uom_qty, instance.is_order_base_currency, tax_included)
        order_line.write({'price_unit': price, 'discount': discount})
        # Odoo and Magento can round the same percentage one cent apart.
        # Preserve the source's exact base and VAT using Odoo 19's native
        # extra_tax_data, which is also passed to full-quantity invoices.
        # Never override a tax-rate/mapping discrepancy: only verified rounding.
        targets = (item.get('_sansha_rounding_targets') or {}).get(line.get('item_id'), (None, None))
        self._magento_preserve_tax_rounding(source, order_line, instance, targets)
        item['_sansha_allocated_discount'] = item.get('_sansha_allocated_discount', 0.0) + allocated
        return True

    def _magento_preserve_tax_rounding(self, source, order_line, instance, targets=(None, None)):
        taxes = order_line.tax_ids
        if len(taxes) > 1 or (taxes and taxes.amount_type != 'percent'):
            return
        rate = taxes.amount if taxes else 0.0
        if source.get('tax_percent') is not None and abs(float(source['tax_percent']) - rate) > 1e-6:
            return
        if source.get('discount_percent') and source.get(
                'base_discount_amount' if instance.is_order_base_currency else 'discount_amount') is None:
            return

        _, _, net, tax, _ = monetary_values(
            source, order_line.product_uom_qty, instance.is_order_base_currency)
        if tax is None:
            return
        currency = order_line.currency_id
        expected_net = currency.round(net) if targets[0] is None else targets[0]
        expected_tax = currency.round(tax) if targets[1] is None else targets[1]
        order_line._compute_amount()
        tolerance = currency.rounding + 1e-8
        # Confirm that the actual mapped VAT agrees with the Magento taxable row.
        # A tiny tax rounding to zero is legitimate; a different rate is not.
        if abs(net * rate / 100 - tax) > tolerance:
            return
        if not taxes and not currency.is_zero(expected_tax):
            return
        # Odoo's unit-price/discount precision can amplify rounding on long
        # quantity lines. Only accept differences explainable by rounding of
        # unit price, discount, and source row; this is not a balancing line.
        unit_precision = self.env['decimal.precision'].precision_get('Product Price')
        discount_precision = self.env['decimal.precision'].precision_get('Discount')
        qty = abs(order_line.product_uom_qty)
        unit_error = 0.5 * 10 ** -unit_precision * qty
        discount_error = abs(order_line.price_unit * qty) * 0.5 * 10 ** -discount_precision / 100
        net_tolerance = tolerance + unit_error + discount_error
        if (abs(order_line.price_subtotal - expected_net) > net_tolerance
                or abs(order_line.price_tax - expected_tax) > tolerance + net_tolerance * abs(rate)/100):
            return
        account_tax = self.env['account.tax']
        base_line = order_line._prepare_base_line_for_taxes_computation()
        base_line['manual_total_excluded_currency'] = expected_net
        base_line['manual_tax_amounts'] = ({
            str(taxes.id): {
                'base_amount_currency': expected_net,
                'tax_amount_currency': expected_tax,
            },
        } if taxes else {})
        order_line.extra_tax_data = account_tax._export_base_line_extra_tax_data(base_line)
        order_line._compute_amount()

    @staticmethod
    def _find_option_desc(item, line_item_id):
        description = ""
        ept_option_title = (item.get("extension_attributes") or {}).get('ept_option_title')
        if ept_option_title:
            for custom_opt_itm in ept_option_title:
                custom_opt = json.loads(custom_opt_itm)
                if line_item_id == int(custom_opt.get('order_item_id')):
                    for option_data in custom_opt.get('option_data'):
                        description += option_data.get('label') + " : " + option_data.get('value') + "\n"
        return description

    def find_order_item(self, items, instance, log_line, line_id):
        for item in items.get('items'):
            if item.get('product_type') == 'configurable' or (item.get('product_type') == 'bundle' and self.env.context.get('bundle_ept')):
                continue
            product_sku = item.get('sku')
            magento_product_obj = self.env['magento.product.product']
            mapping_domain = [('magento_instance_id', '=', instance.id)]
            magento_product = magento_product_obj.search(mapping_domain + [('magento_sku', '=', product_sku)], limit=1) if product_sku else magento_product_obj
            if not magento_product and item.get('product_id'):
                magento_product = magento_product_obj.search(mapping_domain + [('magento_product_id', '=', item['product_id'])], limit=1)
            if not magento_product or not magento_product.odoo_product_id:
                product_obj = self.env['product.product'].search([('default_code', '=', product_sku)])
                if not product_obj:
                    message = ("An order %s will be skipped as the ordered product %s not exists in Odoo. \nBut "
                               "order will be imported and product will be created automatically if "
                               "'Auto Create Product' is enabled in Magento Instance Configuration.") % (
                                  items.get('increment_id'), product_sku)

                    if not instance.auto_create_product:
                        message = _(f"""An order {items.get('increment_id')} was skipped because the ordered 
                                    product {product_sku} not exists in Odoo.""")

                    log_line.create_common_log_line_ept(message=message, module='magento_ept',
                                                        order_ref=items.get('increment_id'),
                                                        magento_order_data_queue_line_id=line_id, model_name=self._name,
                                                        magento_instance_id=instance.id)
                    return False
                if len(product_obj) > 1:
                    message = _(f"""
                    An order {items.get('increment_id')} was skipped because the ordered product {product_sku} 
                    exists multiple times in Odoo.
                    """)
                    log_line.create_common_log_line_ept(message=message, module='magento_ept', order_ref=items.get('increment_id'),
                                                        magento_order_data_queue_line_id=line_id, model_name=self._name,
                                                        magento_instance_id=instance.id)
                    return False
                odoo_product = product_obj
            else:
                odoo_product = magento_product.odoo_product_id
            item.update({'line_product': odoo_product})
        return True

    def __get_custom_option(self, item, line):
        custom_options = ''
        description = self._find_option_desc(item, line.get('item_id'))
        if description:
            product_name = _("Custom Option for Product : %s \n" % line.get('line_product').name)
            custom_options = product_name + description
        return custom_options

    def prepare_order_line_vals(self, item, line, product, price, instance):
        order_qty = float(line.get('qty_ordered', 1.0))
        sale_order = item.get('sale_order_id')
        order_line_ref = line.get('parent_item_id') or line.get('item_id')
        tax_source = priced_item(item, line)
        line_vals = {
            'order_id': sale_order.id,
            'product_id': product.id,
            'company_id': sale_order.company_id.id,
            'name': item.get('name'),
            'description': product.name or (sale_order and sale_order.name),
            'product_uom_id': product.uom_id.id,
            'order_qty': order_qty,
            'price_unit': price,
        }
        line_vals = self.create_sale_order_line_ept(line_vals)
        line_vals.update({
            'magento_sale_order_line_ref': order_line_ref,
        })
        if instance.magento_apply_tax_in_order == 'create_magento_tax':
            if item.get(f'order_tax_{line.get("item_id")}'):
                line_vals.update({'tax_ids': [(6, 0, item.get(f'order_tax_{line.get("item_id")}'))]})
            elif tax_source.get('tax_percent', 0.0):
                pass
            else:
                line_vals.update({'tax_ids': False})

        # Changes by Lakhan Patidar for ticket : 34142 Solve issue with magento in odoo
        store_view = item.get('store_view')
        # website_id = store_view.magento_website_id
        magento_account = instance.magento_analytic_account_id.id if instance.magento_analytic_account_id else False
        if not magento_account:
            magento_account = store_view.magento_website_id.m_website_analytic_account_id.id if store_view.magento_website_id.m_website_analytic_account_id else False
        if magento_account:
            analytic_distribution_dict = {magento_account: 100}
            line_vals.update({'analytic_distribution': analytic_distribution_dict})
        # Changes over for ticket : 34142 Solve issue with magento in odoo
        return line_vals

    def __find_sales_taxes(self, percent, tax_type, instance, apply_tax):
        magento_tax = False
        if apply_tax == "create_magento_tax":
            account_tax_obj = self.env["account.tax"]
            tax_included = (tax_type == 'including_tax')
            if percent > 0.0:
                title = '%s %% ' % percent
                magento_tax = account_tax_obj.get_tax_from_rate(
                    float(percent), title, tax_included)
                if not magento_tax:
                    tax_vals = self.prepare_tax_dict(title, percent, tax_included)
                    tax_vals.update({
                        'invoice_repartition_line_ids': [
                            (6, 0, {
                                'account_id': instance.magento_invoice_tax_account_id.id,
                            })],
                        'refund_repartition_line_ids': [
                            (6, 0, {
                                'account_id': instance.magento_credit_tax_account_id.id,
                            })],
                    })
                    magento_tax = account_tax_obj.sudo().create(tax_vals)
        return magento_tax

    @staticmethod
    def prepare_tax_dict(tax, instance):
        tax_dict = {
            'name': tax.get('tax_title'),
            'description': tax.get('tax_title'),
            'amount_type': 'percent',
            'price_include': tax.get('tax_type'),
            'amount': float(tax.get('tax_percent')),
            'type_tax_use': 'sale',
        }
        if tax.get('line_tax') == 'order':
            tax_dict.update({
                'invoice_repartition_line_ids': [
                    (6, 0, {'account_id': instance.magento_invoice_tax_account_id.id})],
                'refund_repartition_line_ids': [
                    (6, 0, {'account_id': instance.magento_credit_tax_account_id.id,})],
            })
        return tax_dict

    def __create_line_desc_note(self, description, sale_order):
        if description:
            self.env['sale.order.line'].create({
                'name': description,
                'display_type': 'line_note',
                'product_id': False,
                'product_uom_id': False,
                'price_unit': 0,
                'order_id': sale_order.id,
            })

    def create_sale_order_line_ept(self, vals):
        """
        Required data in dictionary :- order_id, name, product_id.
        """
        sale_order_line = self.env['sale.order.line']
        order_line = {
            'order_id': vals.get('order_id', False),
            'product_id': vals.get('product_id', False),
            'company_id': vals.get('company_id', False),
            'name': vals.get('description', ''),
            'product_uom_id': vals.get('product_uom_id')
        }

        new_order_line = sale_order_line.new(order_line)
        # new_order_line.product_id_change()
        new_order_line._compute_name()
        new_order_line._compute_tax_ids()
        new_order_line._onchange_product_id()

        # new_order_line._onchange_product_id_set_customer_lead()
        new_order_line._compute_customer_lead()
        order_line = sale_order_line._convert_to_write({name: new_order_line[name] for name in new_order_line._cache})

        order_line.update({
            'order_id': vals.get('order_id', False),
            'product_uom_qty': vals.get('order_qty', 0.0),
            'price_unit': vals.get('price_unit', 0.0),
            'discount': vals.get('discount', 0.0),
            'state': 'draft',
        })
        return order_line