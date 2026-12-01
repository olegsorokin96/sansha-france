"""Pure selection rules, also exercised without an Odoo runtime."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def classify(reference, rules, override=None):
    if override:
        return override
    code = (reference or '').strip().upper()
    # Longest matching prefix wins; no known prefix means unclassified, not excluded.
    candidates = [(prefix.strip().upper(), key) for prefix, key in rules if prefix.strip()]
    for prefix, key in sorted(candidates, key=lambda x: -len(x[0])):
        if code.startswith(prefix):
            return key
    return None


def period_bounds(date_from, date_to, tz='UTC'):
    if date_from > date_to:
        raise ValueError('The start date must not be after the end date.')
    zone = ZoneInfo(tz or 'UTC')
    start = datetime.combine(date_from, time.min, zone)
    end = datetime.combine(date_to + timedelta(days=1), time.min, zone)
    return (start.astimezone(timezone.utc).replace(tzinfo=None),
            end.astimezone(timezone.utc).replace(tzinfo=None))


def select_customer(selected, purchased, has_sales, mode='none', activity='active'):
    selected, purchased = set(selected), set(purchased)
    if mode not in ('none', 'missing') or activity not in ('active', 'inactive', 'all'):
        raise ValueError('Unknown audience rule.')
    # No-order audiences are independent of every product category setting.
    if activity == 'inactive':
        return not has_sales, set()
    if not selected:
        raise ValueError('Select at least one product category.')
    missing = selected - purchased
    if activity == 'active' and not has_sales:
        return False, missing
    if activity == 'inactive' and has_sales:
        return False, missing
    eligible = not (selected & purchased) if mode == 'none' else bool(missing)
    return eligible, missing


def language_for(preferred, country):
    supported = {'en', 'es', 'de', 'it', 'fr'}
    country_language = {'ES': 'es', 'DE': 'de', 'AT': 'de', 'IT': 'it', 'FR': 'fr'}.get(country)
    if country_language:
        return country_language
    preferred = (preferred or '').split('_')[0].split('-')[0].lower()
    if preferred in supported:
        return preferred
    return {'ES': 'es', 'DE': 'de', 'AT': 'de', 'IT': 'it', 'FR': 'fr'}.get(country, 'en')


def account_key(reference, partner_id):
    code = (reference or '').strip().upper()
    return 'code:' + code if code else 'partner:' + str(partner_id)


def merge_sales(rows):
    rows = list(rows)
    last_dates = [row['last'] for row in rows if row.get('last')]
    return {
        'has_sales': any(row['has_sales'] for row in rows),
        'purchased': set().union(*(row['purchased'] for row in rows)),
        'last': max(last_dates) if last_dates else False,
        'unclassified': any(row.get('unclassified', False) for row in rows),
    }


def normalise_report_text(value):
    label = ' '.join(str(value or '').strip().split())
    return ('text:' + label.casefold(), label) if label else (None, None)
