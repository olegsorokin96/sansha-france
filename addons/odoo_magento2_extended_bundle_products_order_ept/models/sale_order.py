# -*- coding: utf-8 -*-
# See LICENSE file for full copyright and licensing details.
"""For Odoo Magento2 Connector Module.

Custom Sansha behavior for Magento bundle orders:
- do NOT create/find a parent bundle product in Odoo;
- import the selected child SKUs as normal sale order lines;
- split the Magento parent bundle price equally between the child lines;
- put any rounding remainder on the last child line so totals remain exact.
"""
from decimal import Decimal, ROUND_HALF_UP

from odoo import models
from odoo.addons.odoo_magento2_ept.models.order_amounts import expand_bundle_children, order_rounding_targets


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    @staticmethod
    def __find_discount_tax_percent(items):
        percent = False
        for item in items:
            if item.get('product_type') == 'bundle':
                continue
            percent = item.get('tax_percent') if 'tax_percent' in item.keys() and item.get('tax_percent') > 0 else False
            if percent:
                break
        return percent

    @staticmethod
    def _bundle_split_amount(total, count, index, precision='0.01'):
        """Split a monetary total equally, preserving the exact total after rounding."""
        if not count:
            return 0.0
        total_dec = Decimal(str(total or 0))
        quantum = Decimal(precision)
        regular = (total_dec / Decimal(count)).quantize(quantum, rounding=ROUND_HALF_UP)
        if index < count - 1:
            return float(regular)
        return float(total_dec - (regular * Decimal(count - 1)))

    def _expand_magento_bundles_to_children(self, item):
        """Replace Magento bundle parent lines with their selected child SKU lines.

        Magento dynamic-price bundles in our stores carry the whole price/tax on the
        parent line while selected simple children have price 0.  The connector's
        standard bundle extension expects a parent Odoo product/BoM.  Sansha does not
        maintain those dynamic Pack SKUs in Odoo, so we flatten each bundle instead.

        Example: Bundle EUR 29.90 incl. tax with 3 children becomes 9.97, 9.97,
        9.96 incl. tax.  Ex-tax/base/tax amounts are split independently so the
        Magento totals are preserved exactly.
        """
        original_items = item.get('items') or []
        bundle_parents = {
            line.get('item_id'): line
            for line in original_items
            if line.get('product_type') == 'bundle' and line.get('item_id')
        }
        if not bundle_parents:
            return item

        children_by_parent = {}
        for line in original_items:
            parent_id = line.get('parent_item_id')
            if parent_id in bundle_parents:
                children_by_parent.setdefault(parent_id, []).append(line)

        flattened = []
        processed_parents = set()

        for line in original_items:
            # Parent bundle is replaced by its children at this exact position.
            if line.get('product_type') == 'bundle':
                parent_id = line.get('item_id')
                children = children_by_parent.get(parent_id, [])
                if not children:
                    # Keep it unchanged if Magento unexpectedly supplied no children;
                    # standard connector validation will then report the real problem.
                    flattened.append(line)
                    continue

                flattened.extend(expand_bundle_children(line, children))

                processed_parents.add(parent_id)
                continue

            # Original bundle children were already inserted above; do not duplicate.
            if line.get('parent_item_id') in processed_parents or line.get('parent_item_id') in bundle_parents:
                continue

            flattened.append(line)

        item['items'] = flattened
        return item

    def action_confirm(self):
        """Identify Magento orders and pass context used by the connector."""
        if self.magento_instance_id:
            return super(SaleOrder, self.with_context({'is_magento_order': True})).action_confirm()
        return super(SaleOrder, self).action_confirm()

    def create_sale_order_ept(self, item, instance, log_line, line_id):
        # IMPORTANT: flatten bundles BEFORE find_order_item(). This prevents the base
        # connector from trying to find the dynamic Pack6-... parent SKU in Odoo.
        item = self._expand_magento_bundles_to_children(item)

        is_processed = self._find_price_list(item, log_line, line_id, instance)
        order_line = self.env['sale.order.line']
        if is_processed:
            customers = self.__update_partner_dict(item, instance)
            data = self.env['magento.res.partner.ept'].create_magento_customer(customers, True)
            item.update(data)
            is_processed = self.__find_order_warehouse(item, log_line, line_id)
            if is_processed:
                is_processed = order_line.with_context(bundle_ept=True).find_order_item(item, instance, log_line, line_id)
                if not is_processed:
                    return False
                is_processed = self.__find_order_tax(item, instance, log_line, line_id)
                if is_processed:
                    vals = self._prepare_order_dict(item, instance)
                    magento_order = self.create(vals)
                    item.update({'sale_order_id': magento_order})
                    item['_sansha_allocated_discount'] = 0.0
                    item['_sansha_rounding_targets'] = order_rounding_targets(
                        item, instance.is_order_base_currency, magento_order.currency_id.rounding)
                    is_processed = order_line.create_order_line(item, instance, log_line, line_id)
                    if not is_processed:
                        magento_order.unlink()
                        return False
                    self.__create_shipping_order_line(item, instance)
                    self.__create_discount_order_line(item, instance)
                    self._magento_create_additional_charge_lines(item, instance)
                    self._SaleOrder__remove_magento_rounding_lines(item)
                    if not self._magento_validate_import_amounts(item, instance, log_line, line_id):
                        return False
                    self.__process_order_workflow(item, log_line)
        return is_processed
