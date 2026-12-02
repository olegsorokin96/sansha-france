"""Conservative matching of existing category fields; no invented category values."""
import re
import unicodedata

ALIASES = {
    'family': {'family', 'productfamily'},
    'report_category': {'reportcategory', 'reportingcategory'},
    'minor_category': {'minorcategory'},
}


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value or '').lower() if c.isalnum())


def technical_key(name):
    name = re.sub(r'^x_(studio_)?', '', name or '')
    name = re.sub(r'_id(s)?$', '', name)
    return normalized(name)


def pick_field(candidates, purpose):
    """Return (chosen, ambiguous). Product fields take priority over category fields.

    Inherited product/template entries with the same technical name are one match.
    Distinct matching fields remain ambiguous and must be mapped explicitly.
    """
    aliases = ALIASES[purpose]
    matches = [f for f in candidates if normalized(f['label']) in aliases or technical_key(f['name']) in aliases]
    direct = [f for f in matches if f['model'] != 'product.category']
    matches = direct or matches
    by_name = {}
    for match in sorted(matches, key=lambda f: f['model'] != 'product.product'):
        by_name.setdefault(match['name'], match)
    if len(by_name) == 1:
        return next(iter(by_name.values())), []
    return None, list(by_name.values())
