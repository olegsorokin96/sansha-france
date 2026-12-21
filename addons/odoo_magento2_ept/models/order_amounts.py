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


def _restore_pre_discount_row(row, unit, quantity, raw_discount):
    """Reward extensions may store discounted row totals but original prices.

    Detect that case using the unit price rather than the header discount, which
    can be zero even though a reward was distributed among the order items.
    Allow Magento's two-decimal unit price to have been rounded.
    """
    if unit is None or not raw_discount:
        return row
    unit_total = unit * quantity
    tolerance = max(0.01, 0.005 * abs(quantity)) + 1e-8
    if abs(row - unit_total) > tolerance and abs(row + raw_discount - unit_total) <= tolerance:
        return row + raw_discount
    return row


def monetary_values(source, quantity, base=False):
    """Original net/gross row, final net row, VAT and allocated raw discount."""
    def value(field, default=None):
        return currency_value(source, field, base, default)

    quantity = float(quantity or 1)
    raw_discount = abs(value('discount_amount', 0.0))
    net_price = value('price')
    gross_price = value('price_incl_tax')
    net = value('row_total')
    gross = value('row_total_incl_tax')
    if net is None:
        net = (net_price or 0.0) * quantity
    else:
        net = _restore_pre_discount_row(net, net_price, quantity, raw_discount)
    if gross is None:
        gross = gross_price * quantity if gross_price is not None else net
    else:
        gross = _restore_pre_discount_row(gross, gross_price, quantity, raw_discount)

    compensation = value('discount_tax_compensation_amount', 0.0)
    final_net = net - raw_discount + compensation
    tax = value('tax_amount')
    return net, gross, final_net, tax, raw_discount


def line_amounts(source, quantity, base=False, tax_included=False):
    """Return original unit price, discount percent and allocated raw discount."""
    quantity = float(quantity or 1)
    net, gross, final_net, tax, raw_discount = monetary_values(source, quantity, base)
    original = gross if tax_included else net
    discount = 0.0
    if raw_discount and original:
        discount_amount = (
            gross - (final_net + tax) if tax_included and tax is not None
            else raw_discount if tax_included
            else net - final_net
        )
        discount = 100.0 * discount_amount / original
    elif original and source.get('discount_percent') and currency_value(source, 'discount_amount', base) is None:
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
