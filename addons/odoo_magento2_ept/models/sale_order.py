# -*- coding: utf-8 -*-
# See LICENSE file for full copyright and licensing details.
"""
Describes fields and methods for create/ update sale order
"""
import json
import pytz
import time
from datetime import datetime, timedelta
from .order_amounts import currency_value, shipping_item, unallocated_discount, priced_item, order_rounding_targets, header_discount_row, line_amounts, additional_charge_rows
from odoo import models, fields, api, _
from odoo.exceptions import UserError
from .api_request import req
from dateutil import parser

utc = pytz.utc

MAGENTO_DATETIME_FORMAT = '%Y-%m-%d %H:%M:%S'
SALE_ORDER_LINE = 'sale.order.line'

import logging
_logger = logging.getLogger("test_payment")

class SaleOrder(models.Model):
    """
    Describes fields and methods for create/ update sale order
    """
    _inherit = 'sale.order'

    def _get_magento_order_status(self):
        """
        Compute updated_in_magento of order from the pickings.
        """
        for order in self:
            if order.magento_instance_id:
                pickings = order.picking_ids.filtered(lambda x: x.state != "cancel")
                stock_moves = order.order_line.move_ids.filtered(
                    lambda x: not x.picking_id and x.state == 'done')
                if pickings:
                    outgoing_picking = pickings.filtered(
                        lambda x: x.location_dest_id.usage == "customer")
                    if all(outgoing_picking.mapped("is_exported_to_magento")):
                        order.updated_in_magento = True
                        continue
                if stock_moves:
                    order.updated_in_magento = True
                    continue
                order.updated_in_magento = False
                continue
            order.updated_in_magento = False

    def _search_magento_order_ids(self, operator, value):
        if self:
            query = """select so.id from stock_picking sp
                        inner join sale_order so on so.procurement_group_id=sp.group_id                   
                        inner join stock_location on stock_location.id=sp.location_dest_id and stock_location.usage='customer'
                        where sp.is_exported_to_magento %s true and sp.state != 'cancel'
                        """
            if operator == '=':
                query += """union all
                        select so.id from sale_order as so
                        inner join sale_order_line as sl on sl.order_id = so.id
                        inner join stock_move as sm on sm.sale_line_id = sl.id
                        where sm.picking_id is NULL and sm.state = 'done' and so.magento_instance_id notnull"""
            self.env.cr.execute(query, (operator,))
        results = self.env.cr.fetchall()
        order_ids = []
        for result_tuple in results:
            order_ids.append(result_tuple[0])
        order_ids = list(set(order_ids))
        return [('id', 'in', order_ids)]

    magento_instance_id = fields.Many2one(
        'magento.instance',
        string="Magento Instance",
        copy=False,
        help="This field relocates Magento Instance"
    )
    magento_order_id = fields.Char(string="order Id", copy=False, help="Magento Order Id")
    magento_website_id = fields.Many2one(
        "magento.website",
        string="Website",
        help="Magento Website"
    )
    magento_order_reference = fields.Char(
        string="Orders Reference",
        copy=False,
        help="Magento Order Reference"
    )
    store_id = fields.Many2one(
        'magento.storeview',
        string="Storeview",
        help="Magento_store_view"
    )
    is_exported_to_magento_shipment_status = fields.Boolean(
        string="Is Order exported to Shipment Status",
        help="Is exported to Shipment Status"
    )
    magento_payment_method_id = fields.Many2one(
        'magento.payment.method',
        string="Payment Method",
        help="Magento Payment Method"
    )
    magento_shipping_method_id = fields.Many2one(
        'magento.delivery.carrier',
        string="Magento Shipping Method",
        help="Magento Shipping Method"
    )
    order_transaction_id = fields.Char(
        string="Magento Orders Transaction ID",
        help="Magento Orders Transaction ID"
    )
    updated_in_magento = fields.Boolean(
        string="Order fulfilled in magento", compute="_get_magento_order_status",
        search="_search_magento_order_ids",
        copy=False
    )

    _magento_sale_order_unique_constraint = models.Constraint(
                         'unique(magento_order_id,magento_instance_id,magento_order_reference)',
                         "Magento order must be unique")

    def _cancel_order_exportable(self):
        """
        this method will check order is cancel in odoo or not, and invoice is exported or not.
        And shipment done in magento or not
        :return:
        """
        if (self.invoice_ids and True in self.invoice_ids.mapped('is_exported_to_magento')) or \
                (self.picking_ids and self.picking_ids.filtered(
                    lambda x: x.state == 'done' and x.is_exported_to_magento).ids) or self.is_order_cancel_in_magento:
            self.is_cancel_order_exportable = True
        else:
            self.is_cancel_order_exportable = False

    is_cancel_order_exportable = fields.Boolean(string="Is Invoice exportable",
                                                compute='_cancel_order_exportable',
                                                store=False)
    is_order_cancel_in_magento = fields.Boolean(string="Is order cancel in magento",
                                                store=True)

    def create_sale_order_ept(self, item, instance, log_line, line_id):
        is_processed = self._find_price_list(item, log_line, line_id, instance)
        order_line = self.env['sale.order.line']
        if is_processed:
            customers = self.__update_partner_dict(item, instance)
            self._magento_snapshot_existing_b2b_vat(item, instance, customers)
            data = self.env['magento.res.partner.ept'].create_magento_customer(customers, True)
            item.update(data)
            is_processed = self.__find_order_warehouse(item, log_line, line_id)
            if is_processed:
                is_processed = order_line.find_order_item(item, instance, log_line, line_id)
                if is_processed:
                    is_processed = self.__find_order_tax(item, instance, log_line, line_id)
                    if is_processed:
                        vals = self._prepare_order_dict(item, instance)
                        magento_order = self.create(vals)
                        item.update({'sale_order_id': magento_order})
                        item['_sansha_allocated_discount'] = 0.0
                        item['_sansha_rounding_targets'] = order_rounding_targets(
                            item, instance.is_order_base_currency, magento_order.currency_id.rounding)
                        if not order_line.create_order_line(item, instance, log_line, line_id):
                            magento_order.unlink()
                            return False
                        self.__create_shipping_order_line(item, instance)
                        self.__create_discount_order_line(item, instance)
                        self._magento_create_additional_charge_lines(item, instance)
                        self.__remove_magento_rounding_lines(item)
                        if not self._magento_validate_import_amounts(item, instance, log_line, line_id):
                            return False
                        self.__process_order_workflow(item, log_line)
        return is_processed

    def __remove_magento_rounding_lines(self, item):
        sale_order_id = item.get('sale_order_id')
        if not sale_order_id:
            return False
        rounding_product = self.env.ref('odoo_magento2_ept.magento_product_product_rounding',
                                        raise_if_not_found=False)
        if not rounding_product:
            rounding_product = self.env['product.product'].search(
                [('default_code', '=', 'MAGENTO_ROUNDING')], limit=1)
        if not rounding_product:
            return False
        rounding_lines = sale_order_id.order_line.filtered(
            lambda line: line.product_id.id == rounding_product.id)
        if rounding_lines:
            rounding_lines.unlink()
        return True

    @staticmethod
    def __find_order_warehouse(item, log_line, line_id):
        is_processed = True
        if not item.get('website').warehouse_id.id:
            message = _(f"""
            Order {item['increment_id']} was skipped because warehouse is not set for the website 
            {item['website'].name}. Please configure it from Magento2 Connector -> Configuration -> 
            Setting -> Magento websites.
            """)
            log_line.create_common_log_line_ept(message=message, module='magento_ept', order_ref=item['increment_id'],
                                                magento_order_data_queue_line_id=line_id,
                                                magento_instance_id=item.get('instance_id').id)
            is_processed = False
        return is_processed

    def _find_price_list(self, item, log, line_id, instance):
        is_processed = True
        currency = item.get('base_currency_code') if instance.is_order_base_currency else item.get(
            'order_currency_code')
        currency_id = self._find_currency(currency)
        price_list = self.env['product.pricelist'].search([('currency_id', '=', currency_id.id)])
        if price_list:
            price_list = price_list[0]
            item.update({'price_list_id': price_list})
        elif not price_list or price_list.currency_id != currency_id:
            price_list = self.env['product.pricelist'].create({
                'name': " Pricelist - " + currency,
                'currency_id': currency_id.id,
                # 'discount_policy': 'with_discount',
                'company_id': self.company_id.id,
            })
            item.update({'price_list_id': price_list})
        return is_processed

    def _find_currency(self, currency_code):
        currency = self.env['res.currency']
        currency = currency.with_context(active_test=False).search([('name', '=', currency_code)],
                                                                   limit=1)
        if not currency.active:
            currency.write({'active': True})
        return currency

    def __update_partner_dict(self, item, instance):
        addresses = []
        magento_store = instance.magento_website_ids.store_view_ids.filtered(
            lambda l: l.magento_storeview_id == str(item.get('store_id')))
        m_customer_id = self.__get_customer_id(item)
        website_id = magento_store.magento_website_id.magento_website_id
        customers = {
            'instance_id': instance,
            'firstname': item.get('customer_firstname'),
            'lastname': item.get('customer_lastname'),
            'email': item.get('customer_email'),
            'website': magento_store.magento_website_id,
            'website_id': website_id and int(website_id) or '',
            'store_view': magento_store,
            'id': m_customer_id,
            'is_guest': item.get('customer_is_guest'),
            'is_faulty': not item.get('customer_is_guest') and not item.get('customer_id', False),
        }
        if item.get('customer_is_guest'):
            customers.update({
                'firstname': item.get('billing_address').get('firstname'),
                'lastname': item.get('billing_address').get('lastname'),
            })
        b_address = self.__update_partner_address_dict(customers, item.get('billing_address'))
        # The order payload section is authoritative even if address_type is absent.
        b_address.pop('default_shipping', None)
        b_address['default_billing'] = True
        addresses.append(b_address)
        ship_assign = item.get('extension_attributes', dict()).get('shipping_assignments')
        for ship_addr in ship_assign:
            if isinstance(ship_addr, dict) and 'address' in list(
                    ship_addr.get('shipping', {}).keys()):
                ship_addr = ship_addr.get('shipping', dict()).get('address')
                s_address = self.__update_partner_address_dict(customers, ship_addr)
                s_address.pop('default_billing', None)
                s_address['default_shipping'] = True
                addresses.append(s_address)
        customers.update({'addresses': addresses})
        item.update(customers)
        return customers

    @staticmethod
    def __get_customer_id(item):
        customer_id = item.get('customer_id', False)
        if item.get('customer_is_guest'):
            customer_id = "Guest Customer"
        elif not item.get('customer_is_guest') and not item.get('customer_id', False):
            customer_id = "Customer Without Id"
        return customer_id

    @staticmethod
    def __update_partner_address_dict(item, addresses):
        address = {
            'firstname': addresses.get('firstname'),
            'lastname': addresses.get('lastname'),
            'email': item.get('email'),
            'street': addresses.get('street'),
            'city': addresses.get('city'),
            'postcode': addresses.get('postcode'),
            'company': addresses.get('company', False),
            'id': addresses.get('customer_address_id') or addresses.get('entity_id'),
            '_sansha_customer_address_id': addresses.get('customer_address_id'),
            'website_id': item.get('website_id'),
            'customer_id': item.get('id'),
            'region': {
                "region_code": addresses.get('region_code')
            },
            'country_id': addresses.get('country_id'),
            'telephone': addresses.get('telephone')
        }
        if addresses.get('address_type') == 'billing':
            address.update({'default_billing': True})
        if addresses.get('address_type') == 'shipping':
            address.update({'default_shipping': True})
        return address

    def _prepare_order_dict(self, item, instance):
        store_view = item.get('store_view')
        order_vals = {
            'company_id': instance.company_id.id,
            'partner_id': item.get('parent_id'),
            'partner_invoice_id': item.get('invoice'),
            'partner_shipping_id': item.get('delivery') if item.get('delivery') else item.get(
                'invoice'),
            'warehouse_id': item.get('website').warehouse_id.id,
            'picking_policy': item.get('workflow_id') and item.get(
                'workflow_id').picking_policy or False,
            'date_order': item.get('created_at', False),
            'pricelist_id': item.get('price_list_id') and item.get('price_list_id').id or False,
            'team_id': store_view and store_view.team_id and store_view.team_id.id or False,
            'payment_term_id': item.get('payment_term_id').id,
            'carrier_id': item.get('delivery_carrier_id'),
            'client_order_ref': item.get('increment_id')
        }
        # order_vals = self.create_sales_order_vals_ept(order_vals)
        order_vals = self.__update_order_dict(item, instance, order_vals)
        self._magento_apply_destination_fiscal_position(item, instance, order_vals)
        self._magento_apply_verified_b2b_eu_position(item, instance, order_vals)
        return order_vals

    @staticmethod
    def _magento_normalized_vat(value):
        # Normalize formatting only, not a missing or unqualified tax ID.
        value = ''.join(str(value or '').upper().split()).replace('-', '').replace('.', '')
        return value if value.isascii() and value.isalnum() and len(value) > 4 else ''

    def _magento_verified_b2b_channel(self, item, instance):
        """The verified Sansha EU wholesale checkout, with tax billed later."""
        stores = {'20': 'b2beu_fr', '7': 'b2beu_en', '21': 'b2beu_es'}
        store_id = str(item.get('store_id'))
        if store_id not in stores or instance.magento_apply_tax_in_order != 'odoo_tax':
            return False
        store = item.get('store_view')
        if not store or store.magento_storeview_id != store_id or store.magento_storeview_code != stores[store_id]:
            return False
        website = store.magento_website_id
        if website.magento_website_id != '7' or website.name != 'b2b_eu' or store.magento_instance_id != instance:
            return False
        identity = str(item.get('customer_id') or '')
        guest = item.get('customer_is_guest')
        if not identity.isascii() or not identity.isdecimal() or int(identity) <= 0:
            return False
        if guest not in (False, 0, '0') and (guest not in (True, 1, '1') or str(item.get('customer_group_id')) != '2'):
            return False
        payment = item.get('payment') or {}
        workflow = item.get('workflow_id')
        if payment.get('method') != 'banktransfer' or not workflow or workflow.register_payment:
            return False
        base = instance.is_order_base_currency
        if currency_value(item, 'tax_amount', base) != 0.0:
            return False
        for value in (item.get('tax_amount'), item.get('base_tax_amount'),
                      item.get('total_paid'), item.get('base_total_paid'),
                      item.get('total_refunded'), item.get('base_total_refunded'),
                      payment.get('amount_paid'), payment.get('base_amount_paid')):
            if value is not None and float(value) != 0.0:
                return False
        return True

    def _magento_snapshot_existing_b2b_vat(self, item, instance, customers):
        """Read the pre-import customer VAT; never trust a VAT from this order.

        Sansha staff verify the certificate before recording the VAT in Odoo.
        Do not change the existing email/ID selection or partner fields.
        """
        item.pop('_sansha_existing_b2b_vat', None)
        item.pop('_sansha_b2b_exempt_position_id', None)
        if not self._magento_verified_b2b_channel(item, instance):
            return
        Mapper = self.env['magento.res.partner.ept']
        preferred = Mapper._magento_main_links(customers, instance)[:1].partner_id
        existing = Mapper._magento_main_partner_by_email(customers.get('email'), preferred)
        if not existing or not existing.active:
            return
        taxpayer = existing.commercial_partner_id
        vat = self._magento_normalized_vat(taxpayer.vat)
        if vat and taxpayer.country_id:
            item['_sansha_existing_b2b_vat'] = (existing.id, taxpayer.id, vat, taxpayer.country_id.id)

    def _magento_apply_verified_b2b_eu_position(self, item, instance, order_vals):
        """Use the configured Intra-EU B2B position for staff-verified VAT.

        Do not set VIES flags or modify fiscal positions on contacts. Limit
        this to existing, matched wholesale accounts and same-country
        billing/delivery in another EU member state. Other cross-border
        arrangements use the standard fiscal rules, not an inferred exemption.
        """
        snapshot = item.get('_sansha_existing_b2b_vat')
        if not snapshot or not self._magento_verified_b2b_channel(item, instance):
            return
        company = instance.company_id
        origin = company.account_fiscal_country_id or company.country_id
        eu = self.env.ref('base.europe').country_ids
        Partner = self.env['res.partner'].with_company(company)
        partner = Partner.browse(order_vals.get('partner_id'))
        invoice = Partner.browse(order_vals.get('partner_invoice_id'))
        delivery = Partner.browse(order_vals.get('partner_shipping_id')) or invoice
        taxpayer = partner.commercial_partner_id
        country = taxpayer.country_id
        if not country or origin.code != 'FR' or country == origin or country not in eu:
            return
        vat = self._magento_normalized_vat(taxpayer.vat)
        if snapshot != (partner.id, taxpayer.id, vat, country.id):
            item['_sansha_destination_fiscal_position_error'] = "Existing B2B VAT identity changed during import; review"
            return
        if invoice.country_id != country or delivery.country_id != country:
            # Do not silently use domestic/OSS tax or zero for triangular supplies.
            item['_sansha_destination_fiscal_position_error'] = "Verified B2B VAT with different billing/delivery country; review"
            return
        code = country.code
        prefix = 'EL' if code == 'GR' else code
        raw_shipping = (item.get('extension_attributes') or {}).get('shipping_assignments') or []
        raw_invoice = item.get('billing_address') or {}
        raw_addresses = [raw_invoice] + [(a.get('shipping') or {}).get('address') or {} for a in raw_shipping]
        declared_vats = [a.get('vat_id') or a.get('taxvat') for a in raw_addresses]
        declared_vats += [item.get('customer_taxvat'), item.get('taxvat')]
        if (not vat.startswith(prefix) or not any(c.isdigit() for c in vat[2:])
                or not raw_shipping or any(a.get('country_id') != code for a in raw_addresses)
                or any(self._magento_normalized_vat(v) != vat for v in declared_vats if v)
                or any(self._magento_normalized_vat(p.vat) != vat
                       for p in (invoice | delivery) if p.vat)):
            item['_sansha_destination_fiscal_position_error'] = "Verified B2B VAT or country conflict; review"
            return
        Fiscal = self.env['account.fiscal.position'].with_company(company).with_context(lang='en_US')
        positions = Fiscal.search(Fiscal._check_company_domain(company) + [
            ('name', '=', 'EU no tax'), ('auto_apply', '=', True), ('vat_required', '=', True),
            ('country_group_id.country_ids', 'in', [country.id]),
        ]).filtered(lambda p: (not p.country_id or p.country_id == country)
                    and (not delivery.state_id or delivery.state_id not in p.country_group_id.exclude_state_ids)
                    and not p.state_ids and not p.zip_from and not p.zip_to)
        positions = positions.filtered(lambda p: bool(p.tax_ids.filtered(
            lambda t: t.active and t.type_tax_use == 'sale' and t.name == '0% EU G'
            and t.amount_type == 'percent' and not t.amount)))
        if len(positions) != 1:
            item['_sansha_destination_fiscal_position_error'] = "No unique configured EU no tax / 0% EU G fiscal position for verified B2B"
            return
        position = positions
        manual = delivery.property_account_position_id or partner.property_account_position_id
        if manual and manual != position:
            item['_sansha_destination_fiscal_position_error'] = "Manually configured fiscal position conflicts with verified EU B2B VAT; review"
            return
        order_vals['fiscal_position_id'] = position.id
        item['_sansha_destination_fiscal_position_id'] = position.id
        item['_sansha_b2b_exempt_position_id'] = position.id

    def _magento_apply_destination_fiscal_position(self, item, instance, order_vals):
        """For taxable EU consumer imports, use the configured destination position.

        Odoo's normal lookup prefers a manually configured partner fiscal position
        and can return no position if the main contact lacks a country, even with
        a valid delivery address. Do not change the partner or infer a new tax.
        VAT-registered, exempt, non-EU and Magento-tax-mode cases keep their
        existing fiscal rules.
        """
        item.pop('_sansha_destination_fiscal_position_id', None)
        item.pop('_sansha_destination_fiscal_position_error', None)
        if instance.magento_apply_tax_in_order != 'odoo_tax' or (
                currency_value(item, 'tax_amount', instance.is_order_base_currency, 0.0) <= 0):
            return
        company = instance.company_id
        Partner = self.env['res.partner'].with_company(company)
        partner = Partner.browse(order_vals.get('partner_id'))
        invoice = Partner.browse(order_vals.get('partner_invoice_id'))
        delivery = Partner.browse(order_vals.get('partner_shipping_id')) or invoice
        if not partner or not delivery or not delivery.country_id:
            return
        identities = partner | partner.commercial_partner_id | invoice | invoice.commercial_partner_id | delivery
        # A VAT number is treated conservatively as a possible B2B case.
        if any(p.vat for p in identities):
            return
        eu = self.env.ref('base.europe').country_ids
        origin = company.account_fiscal_country_id or company.country_id
        destination = delivery.country_id
        if origin not in eu or destination not in eu:
            return

        Fiscal = self.env['account.fiscal.position'].with_company(company)
        chosen = Fiscal._get_fiscal_position(partner, delivery)
        if not chosen or chosen.country_id != destination:
            positions = Fiscal.search(Fiscal._check_company_domain(company) + [
                ('auto_apply', '=', True), ('country_id', '=', destination.id),
            ])
            chosen = positions._get_first_matching_fpos(delivery)
        if not chosen or chosen.country_id != destination:
            # Do not silently use domestic VAT when destination configuration is absent.
            item['_sansha_destination_fiscal_position_error'] = (
                "No applicable fiscal position configured for VAT-charged delivery to %s" % destination.code)
            return
        if destination != origin and not chosen.tax_ids.filtered(
                lambda t: t.active and t.type_tax_use == 'sale' and (t.amount or t.amount_type == 'group')):
            item['_sansha_destination_fiscal_position_error'] = (
                "Destination fiscal position %s has no configured active sales taxes" % chosen.display_name)
            return
        order_vals['fiscal_position_id'] = chosen.id
        item['_sansha_destination_fiscal_position_id'] = chosen.id

    def __update_order_dict(self, item, instance, order_vals):
        payment_info = item.get('extension_attributes').get('order_response')
        store_view = item.get('store_view')
        website_id = store_view.magento_website_id
        order_vals.update({
            'magento_instance_id': instance.id,
            'magento_website_id': website_id.id,
            'store_id': item.get('store_view').id,
            'auto_workflow_process_id': item.get('workflow_id') and item.get('workflow_id').id,
            'magento_payment_method_id': item.get('payment_gateway'),
            'magento_shipping_method_id': item.get('magento_carrier_id'),
            'is_exported_to_magento_shipment_status': False,
            'magento_order_id': item.get('entity_id'),
            'magento_order_reference': item.get('increment_id'),
            'order_transaction_id': self.__find_transaction_id(payment_info),
        })
        if store_view and not store_view.is_use_odoo_order_sequence:
            name = "%s%s" % (store_view and store_view.sale_prefix or '', item.get('increment_id'))
            order_vals.update({"name": name})
        return order_vals

    @staticmethod
    def __find_transaction_id(payment_info):
        payment_additional_info = payment_info if payment_info else False
        transaction_id = False
        if payment_additional_info:
            for payment_info in payment_additional_info:
                if payment_info.get('key') == 'transaction_id':
                    transaction_id = payment_info.get('value')
        return transaction_id

    def __create_shipping_order_line(self, item, instance):
        order_line = self.env['sale.order.line']
        source = shipping_item(item)
        base = instance.is_order_base_currency
        excl_amount = currency_value(source, 'row_total', base, 0.0)
        incl_amount = currency_value(source, 'row_total_incl_tax', base, 0.0)
        sale_order = item.get('sale_order_id')
        if incl_amount or excl_amount:
            default_product = self.env.ref('odoo_magento2_ept.product_product_shipping')
            product = sale_order.magento_instance_id.shipping_product_id or default_product
            vals = order_line.prepare_order_line_vals(item, {}, product, excl_amount, instance)
            vals['is_delivery'] = True
            if item.get('shipping_tax'):
                vals['tax_ids'] = [(6, 0, item['shipping_tax'])]
            elif instance.magento_apply_tax_in_order == 'create_magento_tax' and not currency_value(
                    source, 'tax_amount', base, 0.0):
                vals['tax_ids'] = [(5, 0, 0)]
            delivery = order_line.create(vals)
            order_line._magento_apply_line_pricing(item, source, delivery, instance)
        return True

    def __find_shipping_tax_percent(self, tax_details, ext_attrs):
        if "item_applied_taxes" in ext_attrs:
            tax_type = self.__find_tax_type(ext_attrs, 'apply_shipping_on_prices')
            for order_res in ext_attrs.get("item_applied_taxes"):
                if order_res.get('type') == "shipping" and order_res.get('applied_taxes'):
                    for tax in order_res.get('applied_taxes', list()):
                        tax_details.append({
                            'line_tax': 'shipping_tax', 'tax_type': tax_type,
                            'tax_title': tax.get('title'),
                            'tax_percent': tax.get('percent', 0)})
        return tax_details

    def __find_tax_percent_title(self, item, instance):
        tax_details = []
        if instance.magento_apply_tax_in_order == 'create_magento_tax':
            if 'apply_discount_on_prices' in (item.get('extension_attributes') or {}):
                tax_type = self.__find_tax_type(item.get('extension_attributes'),
                                                'apply_discount_on_prices')
                tax_percent = self.__find_discount_tax_percent(item.get('items'))
                if tax_percent:
                    tax_name = '%s %% ' % tax_percent
                    tax_details.append(
                        {'line_tax': 'discount_tax', 'tax_type': tax_type, 'tax_title': tax_name,
                         'tax_percent': tax_percent})
            if 'item_applied_taxes' in (item.get('extension_attributes') or {}):
                ext_attrs = item.get('extension_attributes')
                tax_details = self.__find_shipping_tax_percent(tax_details, ext_attrs)
            # else:
            for line in item.get('items'):
                tax_percent = float(priced_item(item, line).get('tax_percent') or 0)
                if tax_percent:
                    tax_name = '%s %% ' % tax_percent
                    tax_type = (item.get('website').tax_calculation_method == 'including_tax')
                    tax_details.append(
                        {'line_tax': f'order_tax_{line.get("item_id")}', 'tax_type': tax_type,
                         'tax_title': tax_name, 'tax_percent': tax_percent})
        return tax_details

    @staticmethod
    def __find_tax_type(ext_attrs, tax):
        tax_type = False
        if tax in ext_attrs:
            tax_price = ext_attrs.get(tax)
            if tax_price == 'including_tax':
                tax_type = True
        return tax_type

    def __create_discount_order_line(self, item, instance):
        order_line = self.env['sale.order.line']
        sale_order = item.get('sale_order_id')
        remaining = unallocated_discount(
            item, item.get('_sansha_allocated_discount', 0.0), instance.is_order_base_currency)
        if not sale_order.currency_id.is_zero(remaining):
            default_product = self.env.ref('odoo_magento2_ept.magento_product_product_discount')
            product = sale_order.magento_instance_id.discount_product_id or default_product
            vals = order_line.prepare_order_line_vals(item, {}, product, -remaining, instance)
            if item.get('discount_tax'):
                vals['tax_ids'] = [(6, 0, item['discount_tax'])]
            breakdown = header_discount_row(item, item.get('_sansha_allocated_discount', 0.0),
                                            instance.is_order_base_currency, sale_order.currency_id.rounding)
            if breakdown is not None and sale_order.currency_id.is_zero(breakdown[1]):
                vals['tax_ids'] = [(5, 0, 0)]
            discount_line = order_line.create(vals)
            if breakdown is not None:
                net, vat = breakdown
                prefix = 'base_' if instance.is_order_base_currency else ''
                source = {prefix+'row_total': net, prefix+'row_total_incl_tax': net+vat,
                          prefix+'tax_amount': vat}
                included = bool(discount_line.tax_ids) and all(discount_line.tax_ids.mapped('price_include'))
                price, _, _ = line_amounts(source, 1, instance.is_order_base_currency, included)
                discount_line.write({'price_unit': price, 'discount': 0})
                order_line._magento_preserve_tax_rounding(source, discount_line, instance)
                return True
            # Convert only the remaining, unallocated header discount if the
            # source discount tax mode differs from the actual Odoo tax mode.
            taxes = discount_line.tax_ids
            source_included = self.__find_tax_type(item.get('extension_attributes') or {}, 'apply_discount_on_prices')
            if len(taxes) == 1 and taxes.amount_type == 'percent':
                factor = 1 + taxes.amount / 100.0
                if factor and source_included != taxes.price_include:
                    discount_line.price_unit = -remaining / factor if source_included else -remaining * factor
        return True

    def _magento_create_additional_charge_lines(self, item, instance):
        """Keep the source charge separate from products, VAT and delivery."""
        sale_order = item['sale_order_id']
        charges = additional_charge_rows(item, instance.is_order_base_currency,
                                         sale_order.currency_id.rounding)
        if not charges:
            return True
        product = instance.shipping_product_id or self.env.ref('odoo_magento2_ept.product_product_shipping')
        lines = self.env['sale.order.line']
        labels = {'cod': _('Magento cash on delivery fee'),
                  'unitemized': _('Magento additional charge (not itemized by API)')}
        for kind, amount in charges:
            vals = lines.prepare_order_line_vals(item, {}, product, amount, instance)
            vals.update({'name': labels[kind], 'price_unit': amount,
                         'discount': 0.0, 'tax_ids': [(5, 0, 0)], 'is_delivery': False})
            lines.create(vals)
        return True

    def _magento_b2b_net_invoice(self, item, instance, order):
        """Sansha B2B: bank transfer AFTER the final Odoo invoice, in any country.

        All other imports retain the original Magento gross/VAT comparison.
        Use the verified B2B website, exact store identity and original addresses,
        never the order number, email, tax rate or pricelist. Keep the existing
        Odoo fiscal position; do not infer a rate or change customer tax settings.
        """
        # Verified on Sansha France Stage (website 7, three language views).
        stores = {'20': 'b2beu_fr', '7': 'b2beu_en', '21': 'b2beu_es'}
        store_id = str(item.get('store_id'))
        if store_id not in stores:
            return False
        store = order.store_id
        website = store.magento_website_id
        if not (store and store.magento_storeview_id == store_id
                and store.magento_storeview_code == stores[store_id]
                and website.magento_website_id == '7' and website.name == 'b2b_eu'
                and website == order.magento_website_id
                and store.magento_instance_id == instance
                and order.magento_instance_id == instance
                and instance.magento_apply_tax_in_order == 'odoo_tax'):
            return False
        payment = item.get('payment') or {}
        if (payment.get('method') != 'banktransfer'
                or order.magento_payment_method_id.payment_method_code != 'banktransfer'
                or not item.get('customer_id')):
            return False
        # Magento order 20000001562 and the other French B2B queue entries
        # mark a wholesale-group customer with a real Magento customer ID as
        # guest (customer_is_guest=1). This bit alone is not reliable. Accept
        # that exact combination only on the already verified B2B website;
        # ordinary guests, other groups and unidentified customers stay strict.
        guest = item.get('customer_is_guest')
        if guest not in (False, 0, '0'):
            customer_id = str(item.get('customer_id') or '')
            if (guest not in (True, 1, '1')
                    or str(item.get('customer_group_id')) != '2'
                    or not customer_id.isascii() or not customer_id.isdecimal()
                    or int(customer_id) <= 0):
                return False
        if not order.auto_workflow_process_id or order.auto_workflow_process_id.register_payment:
            return False
        origin = order.company_id.account_fiscal_country_id or order.company_id.country_id
        billing_country = order.partner_invoice_id.country_id
        destination = order.partner_shipping_id.country_id
        if (order.company_id != instance.company_id or not origin
                or not billing_country or not destination
                or (item.get('billing_address') or {}).get('country_id') != billing_country.code):
            return False
        # The language/store does not determine the tax jurisdiction. Check
        # each original shipping address against the address Odoo actually uses;
        # billing and shipping may legitimately be in different countries.
        shipping = (item.get('extension_attributes') or {}).get('shipping_assignments') or []
        if not shipping or any(
                (((a.get('shipping') or {}).get('address') or {}).get('country_id') != destination.code)
                for a in shipping):
            return False
        # Both currencies must agree that nothing has been charged/refunded.
        # Missing optional Magento paid/refunded fields are normal for a bank
        # transfer order; a nonzero value is never treated as an HT order.
        for value in (item.get('tax_amount'), item.get('base_tax_amount'),
                      item.get('total_paid'), item.get('base_total_paid'),
                      item.get('total_refunded'), item.get('base_total_refunded'),
                      payment.get('amount_paid'), payment.get('base_amount_paid')):
            if value is not None and float(value) != 0.0:
                return False
        base = instance.is_order_base_currency
        total = currency_value(item, 'grand_total', base)
        tax = currency_value(item, 'tax_amount', base)
        if total is None or total <= 0 or tax != 0.0:
            return False
        # Refuse ambiguous header discounts/fees: applying only an HT check
        # to a tax-free adjustment could overstate the actual invoice VAT.
        if (not order.currency_id.is_zero(unallocated_discount(
                item, item.get('_sansha_allocated_discount', 0.0), base))
                or additional_charge_rows(item, base, order.currency_id.rounding)):
            return False
        position = order.fiscal_position_id
        position_country = position.country_id
        taxes = order.order_line.tax_ids.filtered(
            lambda t: t.amount or t.amount_type == 'group')
        if not taxes:
            return False
        if destination == origin:
            # Preserve the existing domestic B2B rule.
            if position_country and position_country != origin:
                return False
            if any(t.country_id != origin for t in taxes):
                return False
        else:
            # Odoo OSS taxes can have the company's country_id (FR even for
            # Spanish or Bulgarian VAT). Validate the actual mapped tax IDs,
            # not the numeric rate or account.tax.country_id alone. Positive
            # VAT abroad requires an explicit destination fiscal position.
            # Genuine VAT-exempt orders still pass the ordinary strict check.
            if not position or position_country != destination:
                return False
            if taxes - position.tax_ids:
                return False
        return True

    def _magento_validate_import_amounts(self, item, instance, log_line, line_id):
        """Never auto-confirm/invoice/pay a Magento order with different totals."""
        order = item['sale_order_id']
        currency = order.currency_id
        base = instance.is_order_base_currency
        expected_total = currency_value(item, 'grand_total', base)
        expected_tax = currency_value(item, 'tax_amount', base)
        mismatches = []
        destination_error = item.get('_sansha_destination_fiscal_position_error')
        if destination_error:
            mismatches.append(destination_error)
        required_position = item.get('_sansha_destination_fiscal_position_id')
        if required_position:
            position = self.env['account.fiscal.position'].browse(required_position)
            if order.fiscal_position_id != position:
                mismatches.append("Fiscal position Odoo=%s expected=%s" % (
                    order.fiscal_position_id.display_name, position.display_name))
            origin = order.company_id.account_fiscal_country_id or order.company_id.country_id
            if position.country_id != origin:
                # The tax amount alone cannot distinguish e.g. France 20%,
                # Bulgaria 20% and Austria 20%. Check the mapped tax records.
                actual_taxes = order.order_line.tax_ids.filtered(
                    lambda t: t.amount or t.amount_type == 'group')
                unexpected = actual_taxes - position.tax_ids
                if unexpected:
                    mismatches.append("Incorrect destination tax IDs %s for %s" % (
                        unexpected.ids, position.display_name))
        exempt_position = item.get('_sansha_b2b_exempt_position_id')
        if exempt_position:
            position = self.env['account.fiscal.position'].browse(exempt_position)
            if order.fiscal_position_id != position or not currency.is_zero(order.amount_tax):
                mismatches.append("Verified EU B2B order must use the configured zero-tax fiscal position")
            taxes = order.order_line.tax_ids
            if (taxes - position.tax_ids or taxes.filtered(
                    lambda t: t.amount or t.amount_type == 'group')):
                mismatches.append("Incorrect tax records on verified EU B2B order")
            if order.order_line.filtered(lambda l: l.magento_sale_order_line_ref and
                    l.price_unit > 0 and not l.tax_ids):
                mismatches.append("Missing configured zero-tax record on verified EU B2B product")
        # No change to the original gross/VAT check except for explicitly
        # identified unpaid B2B orders with zero Magento VAT and verified tax mapping.
        if (not exempt_position and expected_tax == 0.0 and expected_total is not None
                and self._magento_b2b_net_invoice(item, instance, order)):
            if currency.compare_amounts(order.amount_untaxed, expected_total):
                mismatches.append("B2B Net Total Magento=%s Odoo=%s" % (
                    expected_total, order.amount_untaxed))
        else:
            if expected_total is None or currency.compare_amounts(order.amount_total, expected_total):
                mismatches.append("Grand Total Magento=%s Odoo=%s" % (expected_total, order.amount_total))
            if expected_tax is not None and currency.compare_amounts(order.amount_tax, expected_tax):
                mismatches.append("VAT Magento=%s Odoo=%s" % (expected_tax, order.amount_tax))
        if not mismatches:
            return True
        log_line.create_common_log_line_ept(
            message="Magento order %s not imported: %s. Check tax/discount/reward allocation and rounding." % (
                item.get('increment_id'), "; ".join(mismatches)),
            module='magento_ept', order_ref=item.get('increment_id'),
            magento_order_data_queue_line_id=line_id, model_name=self._name, magento_instance_id=instance.id)
        # Leave the queue retryable; no mismatched sale order may be confirmed.
        order.unlink()
        item.pop('sale_order_id', None)
        return False

    @staticmethod
    def __find_discount_tax_percent(items):
        percent = False
        for item in items:
            percent = item.get('tax_percent') if 'tax_percent' in item.keys() and item.get(
                'tax_percent') > 0 else False
            if percent:
                break
        return percent

    def __find_order_tax(self, item, instance, log_line, line_id):
        order_line = self.env['sale.order.line']
        account_tax_obj = self.env['account.tax']
        tax_details = self.__find_tax_percent_title(item, instance)
        tax_id_list = []
        country_name = False
        assignments = (item.get('extension_attributes') or {}).get('shipping_assignments') or []
        shipping_details = ((assignments[0].get('shipping') or {}).get('address')
                            if assignments else item.get('billing_address'))
        if shipping_details:
            country_code = shipping_details.get('country_id')
            country_name = self.env['res.partner'].get_country(country_code)
        for tax in tax_details:
            tax_id = account_tax_obj.get_tax_from_rate(
                float(tax.get('tax_percent')), tax.get('tax_title'), tax.get('tax_type'))
            if tax_id and not tax_id.active:
                message = _(f"""
                Order {item['increment_id']} was skipped because the tax {tax_id.name}% was not found. 
                The connector is unable to create new tax {tax_id.name}%, kindly check the tax 
                {tax_id.name}% has been archived? 
                """)
                log_line.create_common_log_line_ept(message=message, module='magento_ept', order_ref=item['increment_id'],
                                                    magento_order_data_queue_line_id=line_id, model_name=self._name,
                                                    magento_instance_id=instance.id)
                return False
            if not tax_id:
                tax_vals = order_line.prepare_tax_dict(tax, instance)
                tax_id = account_tax_obj.sudo().create(tax_vals)
            if tax.get('line_tax') != 'shipping_tax':
                item.update({tax.get('line_tax'): tax_id.ids})
            else:
                tax_id_list.append(tax_id.id)
        if tax_id_list:
            item.update({'shipping_tax': tax_id_list})
        return True

    def __process_order_workflow(self, item, log_line):
        sale_workflow = self.env['sale.workflow.process.ept']
        sale_order = item.get('sale_order_id')
        # Changes On 04.12.2023 by Ketan Chauhan
        # set and pass context in sale order self object to magento order status
        # magento_order_status is used in new inherited "validate_and_paid_invoices_ept" method
        # magento_order_status is used for by-pass invoice validate and invoice paid process...
        # if magento order is pending
        ctx = self.env.context.copy()
        ctx.update({'is_invoice': item.get('extension_attributes').get('is_invoice')})
        if item.get('status') == 'complete' or \
                (item.get('status') == 'processing' and
                 item.get('extension_attributes').get('is_shipment')):
            sale_order.auto_workflow_process_id.with_context(ctx).shipped_order_workflow_ept(
                sale_order.with_context(ctx))
        else:
            sale_workflow.with_context(ctx).auto_workflow_process_ept(
                sale_order.auto_workflow_process_id.id, [sale_order.id])
        if item.get('status') == 'complete' or \
                (item.get('status') == 'processing' and
                 item.get('extension_attributes').get('is_invoice')) and \
                sale_order.invoice_ids:
            # Here the magento order is complete state or
            # processing state with invoice so invoice is already created
            # So Make the Export invoice as true to hide Export invoice button from invoice.
            sale_order.invoice_ids.write({'is_exported_to_magento': True})

    def cancel_order_from_magento(self):
        """
        this method will call while sale order cancel from webhook
        :return:
        """
        log_msg = ""
        result = False
        try:
            result = super(SaleOrder, self).with_context(disable_cancel_warning=True).action_cancel()
        except Exception as error:
            log_msg = error
        if not result:
            message = "Order {} could not be cancelled in Odoo via webhook. \n".format(
                self.magento_order_reference) + str(log_msg)
            log_line = self.env['common.log.lines.ept']
            log_line.create_common_log_line_ept(message=message, module='magento_ept', res_id=self.id,
                                                operation_type='import', model_name='sale.order',
                                                magento_instance_id=self.magento_instance_id.id, order_ref=self.name)
        self.env.cr.commit()
        return True

    def import_cancel_order(self, **kwargs):
        """
        This method use for import cancel order from magento.
        @:return:result
        :return:
        """
        instance = kwargs.get('instance')
        order_queue = self.env['magento.order.data.queue.ept']
        orders = order_queue._get_order_response(instance, kwargs, False)
        for order in orders['items']:
            order_id = order.get('entity_id', 0)
            sale_order = self.search([('magento_instance_id', '=', instance.id),
                                      ('magento_order_id', '=', str(order_id))], limit=1)
            if sale_order:
                sale_order.sudo().cancel_order_from_magento()
        return True

    def cancel_order_in_magento(self):
        """
        This method use for cancel order in magento.
        @return: result
        """
        result = super(SaleOrder, self).action_cancel()
        magento_order_id = self.magento_order_id
        if magento_order_id:
            magento_instance = self.magento_instance_id
            try:
                api_url = '/V1/orders/%s/cancel' % magento_order_id
                result = req(magento_instance, api_url, 'POST')
                if result:
                    self.is_order_cancel_in_magento = True
            except Exception:
                raise UserError("Error while requesting cancel order")
        return result

    def _prepare_invoice(self):
        """
        This method is used for set necessary value(is_magento_invoice,
        is_exported_to_magento,magento_instance_id) in invoice.
        :return:
        """
        invoice_vals = super(SaleOrder, self)._prepare_invoice()
        if self.magento_payment_method_id:
            invoice_vals['magento_payment_method_id'] = self.magento_payment_method_id.id
        if self.magento_instance_id:
            invoice_vals.update({
                'magento_instance_id': self.magento_instance_id.id,
                'is_magento_invoice': True,
                'is_exported_to_magento': False
            })
        return invoice_vals

    def validate_and_paid_invoices_ept(self, work_flow_process_record):
        """
        Inherit this method from common connector:sale order
        According to the workflow configuration, It will create invoices, validate them and register payment.
        but changes is flow is, if magento order status is pending then only create draft invoice, do not validate
        and register payment
        changes by @Ketan Chauhan On 04.Dec.2023 when magento migration in v17

        :param : work_flow_process_record: sale.workflow.process.ept()
        :return: True
        """
        self.ensure_one()
        if not self.magento_instance_id:
            return super(SaleOrder, self).validate_and_paid_invoices_ept(work_flow_process_record)

        if work_flow_process_record.create_invoice:
            if work_flow_process_record.invoice_date_is_order_date:
                # if self.check_fiscal_year_lock_date_ept():
                #     return True
                if self.check_fiscal_year_lock_date_ept():
                    return True
            if work_flow_process_record.sale_journal_id:
                invoices = self.with_context(journal_ept=work_flow_process_record.sale_journal_id)._create_invoices()
            else:
                invoices = self._create_invoices()
            self.validate_invoice_ept(invoices)
            if work_flow_process_record.register_payment:
                is_invoice = True
                _logger.info(self.env.context)
                if self.env.context.get('is_invoice') is not None:
                    is_invoice = self.env.context.get('is_invoice')
                if self.magento_instance_id and not is_invoice:
                    return True
                _logger.info("Going to create payment....")
                self.paid_invoice_ept(invoices)
        return True

    def open_order_in_magento(self):
        """
        This method is used for open order in magento
        """
        m_url = self.magento_instance_id.magento_admin_url
        m_order_id = self.magento_order_id
        if m_url:
            return {
                'type': 'ir.actions.act_url',
                'url': '%s/sales/order/view/order_id/%s' % (m_url, m_order_id),
                'target': 'new',
            }
