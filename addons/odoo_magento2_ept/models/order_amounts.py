"""Magento monetary values used by sale order imports (independent of Odoo ORM)."""
from copy import deepcopy
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP


def currency_value(data, field, base=False, default=None):
    value = data.get(('base_' if base else '') + field)
    return float(value) if value is not None else default


def priced_item(order, line):
    """Configurable products carry financial fields on their parent."""
    if (line.get('parent_item') or {}).get('product_type') == 'configurable':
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
    normalized = (source.get('_sansha_bundle_money') or {}).get('base' if base else 'order')
    if normalized is not None:
        return tuple(normalized)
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
        if gross_price is not None:
            gross = gross_price * quantity
        elif source.get('tax_percent') is not None:
            gross = net * (1 + float(source['tax_percent']) / 100)
        elif not raw_discount and value('tax_amount') is not None:
            gross = net + value('tax_amount')
        else:
            gross = net
    else:
        gross = _restore_pre_discount_row(gross, gross_price, quantity, raw_discount)

    compensation = value('discount_tax_compensation_amount', 0.0)
    if value('discount_amount') is None and source.get('discount_percent'):
        raw_discount = net * float(source['discount_percent']) / 100
        compensation = 0.0
    final_net = net - raw_discount + compensation
    tax = value('tax_amount')
    if tax is None and source.get('tax_percent') is not None and float(source['tax_percent']) == 0:
        tax = 0.0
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


def _decimal(value):
    return Decimal(str(value))


def allocate_rounded(values, target, quantum):
    """Distribute rounding only when the header agrees with the raw source sum.

    Return None on a real accounting discrepancy; never manufacture a balancing
    discount or change VAT just to make the grand total fit. Supports 0.01, 0.05
    and currencies with other increments.
    """
    if target is None or any(v is None for v in values) or not values:
        return None
    q = _decimal(quantum)
    if q <= 0:
        return None
    raw = [_decimal(v) / q for v in values]
    desired = (_decimal(target) / q).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    if sum(raw).quantize(Decimal(1), rounding=ROUND_HALF_UP) != desired:
        return None
    floors = [v.to_integral_value(rounding=ROUND_FLOOR) for v in raw]
    remainder = int(desired - sum(floors))
    if not 0 <= remainder <= len(raw):
        return None
    order = sorted(range(len(raw)), key=lambda i: raw[i] - floors[i], reverse=True)
    for i in order[:remainder]:
        floors[i] += 1
    return [float(v*q) for v in floors]


def additional_charge_rows(order, base, quantum):
    """Explicit COD fee plus independently reconciled, unitemized Magento charge.

    Some Sansha stores add a protection charge to grand_total but do not expose
    it as a REST extension attribute. Do not infer this from *Odoo* totals. Only
    reconcile a positive Magento header charge if every undiscounted product,
    shipping and tax component independently agrees with the source header.
    Unknown/discounted discrepancies remain subject to the normal validation.
    """
    ext = order.get('extension_attributes') or {}
    fee = currency_value(ext, 'cash_on_delivery_fee', base, 0.0)
    if fee < 0:
        return []
    q = _decimal(quantum)
    if q <= 0:
        return []
    rounded = lambda v: (_decimal(v)/q).quantize(Decimal(1), rounding=ROUND_HALF_UP)*q
    result = [('cod', float(rounded(fee)))] if rounded(fee) > 0 else []
    fields = ('grand_total', 'tax_amount', 'subtotal', 'subtotal_incl_tax',
              'shipping_amount', 'shipping_incl_tax', 'shipping_tax_amount')
    values = [currency_value(order, field, base) for field in fields]
    if any(v is None for v in values):
        return result
    total, tax, subtotal, subtotal_gross, ship, ship_gross, ship_tax = values
    if any(currency_value(order, f, base, 0.0) for f in (
            'discount_amount', 'shipping_discount_amount',
            'discount_tax_compensation_amount', 'shipping_discount_tax_compensation_amount')):
        return result
    if any(ext.get(k) for k in ('rewards_discount','rewards_base_discount','rewards_spend')):
        return result
    items = order.get('items') or []
    if any(l.get('product_type') == 'bundle' for l in items):
        return result
    rows = [monetary_values(priced_item(order, l), l.get('qty_ordered', 1), base)
            for l in items if l.get('product_type') != 'configurable']
    if not rows or any(r[3] is None or r[4] or abs(r[0]-r[2]) > 1e-8 for r in rows):
        return result
    # Verify both HT and TTC, including the independent tax total. A missing
    # SKU, wrong tax, or discount cannot be silently turned into a charge.
    checks = [(sum(r[0] for r in rows), subtotal),
              (sum(r[1] for r in rows), subtotal_gross),
              (sum(r[3] for r in rows) + ship_tax, tax),
              (subtotal + tax - ship_tax, subtotal_gross),
              (ship + ship_tax, ship_gross)]
    if any(rounded(a) != rounded(b) for a,b in checks):
        return result
    pending = rounded(_decimal(total) - _decimal(subtotal) - _decimal(ship)
                      - _decimal(tax) - sum((_decimal(v) for _,v in result), Decimal(0)))
    # A one-minor-unit difference may just be Magento rounding, not a charge.
    if pending > q:
        result.append(('unitemized', float(pending)))
    return result


def order_rounding_targets(order, base, quantum):
    """Build exact per-line rounded amounts from the order's own source data."""
    total = currency_value(order, 'grand_total', base)
    vat = currency_value(order, 'tax_amount', base)
    if total is None or vat is None:
        return {}
    entries = []
    for line in order.get('items') or []:
        if line.get('product_type') == 'bundle':
            # Unexpanded bundles need their usual validation, not a second split.
            return {}
        if line.get('product_type') == 'configurable':
            continue
        key = line.get('item_id')
        if key is None or any(k == key for k, _ in entries):
            return {}
        entries.append((key, monetary_values(priced_item(order, line), line.get('qty_ordered', 1), base)))
    shipping = shipping_item(order)
    entries.append((None, monetary_values(shipping, 1, base)))
    # Missing shipping tax for zero delivery is unambiguously zero.
    entries = [(k, (n, g, f, (0.0 if k is None and not n and not g and t is None else t), d))
               for k, (n,g,f,t,d) in entries]
    if unallocated_discount(order, sum(v[4] for _,v in entries), base) > quantum / 2:
        return {}
    charges = sum(v for _, v in additional_charge_rows(order, base, quantum))
    nets = allocate_rounded([v[2] for _,v in entries], total-vat-charges, quantum)
    taxes = allocate_rounded([v[3] for _,v in entries], vat, quantum)
    # Each dimension is independently validated against the source sum.
    return {k: (nets[i] if nets is not None else None,
                taxes[i] if taxes is not None else None) for i,(k,_) in enumerate(entries)}


def expand_bundle_children(parent, children):
    """Sansha: flatten packs to selected physical SKUs, once per child.

    Parent-priced packs keep equal row shares (not equal unit price); preserve
    child-priced dynamic packs if Magento supplies their own monetary data.
    Normalized rows retain all precision until the order currency is known.
    """
    if not children:
        return []
    parent_qty = float(parent.get('qty_ordered') or 1)
    result = []
    fields = ('price', 'price_incl_tax', 'row_total', 'row_total_incl_tax',
              'tax_amount', 'discount_amount', 'discount_tax_compensation_amount')
    for child in children:
        line = deepcopy(child)
        line.pop('parent_item', None)
        line.pop('parent_item_id', None)
        result.append(line)
    for base in (False, True):
        prefix = 'base_' if base else ''
        if not any(prefix+f in parent for f in fields):
            continue
        parent_money = monetary_values(parent, parent_qty, base)
        children_money = [monetary_values(c, c.get('qty_ordered', 1), base) for c in children]
        if not (parent_money[0] or parent_money[1]) and any(m[0] or m[1] for m in children_money):
            continue  # genuine dynamic-price bundle: preserve the children
        if any(m[0] or m[1] for m in children_money) and all(
                v is not None and all(m[i] is not None for m in children_money)
                and abs(sum(m[i] for m in children_money)-v) <= 0.005
                for i,v in enumerate(parent_money)):
            continue  # parent is a roll-up of already priced children
        if not any(v for v in parent_money):
            continue
        count = len(result)
        # Equal raw shares, with an exact final remainder; VAT stays attached to
        # the physical lines and order_rounding_targets distributes minor units.
        for i, line in enumerate(result):
            shares = []
            for v in parent_money:
                if v is None:
                    shares.append(None)
                else:
                    dec = _decimal(v)
                    average = dec / count
                    shares.append(float(dec - average*(count-1) if i == count-1 else average))
            net, gross, final_net, tax, raw_discount = shares
            qty = float(line.get('qty_ordered') or 1)
            line.setdefault('_sansha_bundle_money', {})['base' if base else 'order'] = shares
            for key, value in (('price',net/qty), ('price_incl_tax',gross/qty), ('row_total',net),
                               ('row_total_incl_tax',gross), ('discount_amount',raw_discount),
                               ('tax_amount',tax), ('discount_tax_compensation_amount',final_net-net+raw_discount)):
                if value is not None:
                    line[prefix+key] = value
            if parent.get('tax_percent') is not None:
                line['tax_percent'] = parent['tax_percent']
            if parent.get('discount_percent') is not None:
                line['discount_percent'] = parent['discount_percent']
    return result


def header_discount_row(order, allocated, base, quantum):
    """Use explicit Magento header discount only when source totals reconcile.

    Return signed HT and VAT. Some installations express header discounts TTC,
    others HT. Source line totals and tax determine the actual financial delta.
    Never treat an unrelated missing charge/credit as a discount.
    """
    remaining = unallocated_discount(order, allocated, base)
    total = currency_value(order, 'grand_total', base)
    vat = currency_value(order, 'tax_amount', base)
    if remaining <= quantum/2 or total is None or vat is None:
        return None
    rows = [monetary_values(priced_item(order, l), l.get('qty_ordered', 1), base)
            for l in order.get('items') or [] if l.get('product_type') not in ('configurable','bundle')]
    if any(l.get('product_type') == 'bundle' for l in order.get('items') or []):
        return None
    ship = monetary_values(shipping_item(order), 1, base)
    if ship[3] is None and not ship[0] and not ship[1]:
        ship = (ship[0],ship[1],ship[2],0.0,ship[4])
    rows.append(ship)
    if any(r[3] is None for r in rows):
        return None
    charges = sum(v for _, v in additional_charge_rows(order, base, quantum))
    net_delta = total - vat - charges - sum(r[2] for r in rows)
    tax_delta = vat - sum(r[3] for r in rows)
    allowance = quantum + 1e-8
    if net_delta > allowance or tax_delta > allowance:
        return None
    if min(abs(-net_delta-remaining), abs(-net_delta-tax_delta-remaining)) > allowance:
        return None
    return min(0.0, net_delta), min(0.0, tax_delta)
