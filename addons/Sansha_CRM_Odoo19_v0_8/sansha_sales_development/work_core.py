"""Pure rules shared by the work queue and its regression tests."""
from datetime import timedelta
from collections.abc import Iterable

RESULT_DAYS = {'no_answer': 3, 'interested': 5, 'catalog': 5, 'price': 7, 'later': 14, 'declined': 0, 'other': 7}

def queue_state(today, deadlines, terminal=False):
    if terminal:
        return 'closed'
    if not deadlines:
        return 'missing'
    deadline = min(deadlines)
    if deadline < today:
        return 'overdue'
    if deadline == today:
        return 'today'
    if deadline <= today + timedelta(days=7):
        return 'week'
    return 'later'

def priority_score(total, threshold, last_order, today, has_sales, missing_categories):
    score, reasons = 0, []
    if total >= threshold > 0:
        score += 40
        reasons.append('High historical sales')
    if last_order and (today - last_order).days >= 120:
        score += 30
        reasons.append('No confirmed order for 120+ days')
    if has_sales and missing_categories:
        score += 20
        reasons.append('Buys other categories')
    return score, reasons


def search_values(value):
    """Odoo 19 normalizes equality to membership in an OrderedSet.

    Strings are scalar selection keys, while all iterable containers (including
    MutableSet/OrderedSet, frozenset and generators) contain the actual keys.
    """
    return set(value) if isinstance(value, Iterable) and not isinstance(value, (str, bytes)) else {value}


def matches_search(actual, operator, value):
    if operator in ('=', 'in'):
        return actual in search_values(value)
    if operator in ('!=', 'not in'):
        return actual not in search_values(value)
    if operator == '>=':
        return actual >= value
    if operator == '>':
        return actual > value
    if operator == '<=':
        return actual <= value
    if operator == '<':
        return actual < value
    raise ValueError('Unsupported filter operator: %s' % operator)


def purchase_breakdown(lines):
    """Group by actual category/UoM identities; missing display names are safe.

    Never compare Odoo False with text, and never merge different units just
    because their translated/display names are identical or missing.
    """
    groups = {}
    def label(value, fallback):
        return str(value).strip() if value is not None and value is not False and str(value).strip() else fallback
    for line in lines:
        key = (line['category_id'] or 0, line['uom_id'] or 0)
        category = label(line['category_label'], 'Unclassified category')
        unit = label(line['uom_label'], 'Unspecified unit')
        if key not in groups:
            groups[key] = [category, 0, unit]
        row = groups[key]
        row[1] += line['quantity']
        if row[0] == 'Unclassified category' and category != row[0]: row[0] = category
        if row[2] == 'Unspecified unit' and unit != row[2]: row[2] = unit
    keys = sorted(groups, key=lambda key: (groups[key][0].casefold(), groups[key][2].casefold(), str(key[0]), str(key[1])))
    return [tuple(groups[key]) for key in keys]


def purchase_model_identity(field_id, family_key, family_label, template_id, template_name, line_id, line_name):
    """Use Family as the model, with an explicit non-guessed fallback."""
    if family_key:
        return 'family:%s:%s' % (field_id,family_key), str(family_label or 'Unnamed Family')
    group='template:%s' % template_id if template_id else 'line:%s' % line_id
    return group,'Family not set — %s' % (template_name or line_name or 'Unknown product')
