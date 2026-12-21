"""Magento monetary values used by sale order imports (independent of Odoo ORM)."""


def currency_value(data, field, base=False, default=None):
    value = data.get(('base_' if base else '') + field)
    return float(value) if value is not None else default


def priced_item(order, line):
    """Configurable products carry financial fields on their parent."""
    if line.get('parent_item'):
        return line['parent_item']
    parent_id = line.get('parent_item_id')
    if parent_id:
        for parent in order.get('items', []):
            if parent.get('item_id') == parent_id and parent.get('product_type') == 'configurable':
                return parent
    return line


def line_amounts(source, quantity, base=False, tax_included=False):
    """Return original unit price, discount percent and allocated raw discount.

    Magento row_total excludes tax and discounts; row_total_incl_tax includes
    tax before discounts. For discounts on tax-included prices, Magento records
    the tax part of the discount as discount_tax_compensation_amount.
    The actual Odoo tax's inclusion mode determines which price to import.
    """
    def value(field, default=None):
        return currency_value(source, field, base, default)

    quantity = float(quantity or 1)
    net = value('row_total')
    if net is None:
        net = value('price', 0.0) * quantity
    gross = value('row_total_incl_tax')
    if gross is None:
        gross_price = value('price_incl_tax')
        gross = gross_price * quantity if gross_price is not None else net

    raw_discount = abs(value('discount_amount', 0.0))
    compensation = value('discount_tax_compensation_amount', 0.0)
    tax = value('tax_amount')
    original = gross if tax_included else net
    discount = 0.0
    if raw_discount and original:
        net_discount = raw_discount - compensation
        if tax_included:
            # Final taxable row: net - discount + compensation + actual VAT.
            discount_amount = gross - (net - net_discount + tax) if tax is not None else raw_discount
        else:
            discount_amount = net_discount
        discount = 100.0 * discount_amount / original
    elif original and source.get('discount_percent') and value('discount_amount') is None:
        discount = float(source['discount_percent'])
    return original / quantity, discount, raw_discount


def shipping_item(order):
    """Normalize shipping amounts to the same fields as a Magento item."""
    result = {}
    for prefix in ('', 'base_'):
        for target, source in (
            ('row_total', 'shipping_amount'),
            ('row_total_incl_tax', 'shipping_incl_tax'),
            ('tax_amount', 'shipping_tax_amount'),
            ('discount_amount', 'shipping_discount_amount'),
            ('discount_tax_compensation_amount', 'shipping_discount_tax_compensation_amount'),
        ):
            key = prefix + source
            if key in order:
                result[prefix + target] = order[key]
    return result


def unallocated_discount(order, allocated, base=False):
    """Only import the part of the order discount not already on lines/shipping.

    Reward extensions can distribute discounts into items without also including
    them in the standard header discount amount. Do not subtract these twice.
    """
    return max(0.0, abs(currency_value(order, 'discount_amount', base, 0.0)) - allocated)
