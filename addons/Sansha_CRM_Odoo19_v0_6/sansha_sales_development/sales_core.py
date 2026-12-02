"""Deterministic account-health, recommendation and mail rules. No external AI."""
from datetime import timedelta
from statistics import median
from email.utils import parseaddr


def cadence_health(order_dates, today, minimum_orders=4, late_factor=1.5):
    dates = sorted({d for d in order_dates if d and d <= today})
    if len(dates) < minimum_orders:
        return {'state': 'insufficient', 'interval': 0, 'elapsed': (today-dates[-1]).days if dates else 0,
                'expected': None, 'reason': 'At least four distinct ordering days are required.'}
    dates = dates[-7:]
    gaps = [(b-a).days for a,b in zip(dates,dates[1:])]
    interval = max(1, round(median(gaps)))
    elapsed = (today-dates[-1]).days
    state = 'risk' if elapsed >= interval*late_factor else 'watch' if elapsed >= interval else 'healthy'
    return {'state': state, 'interval': interval, 'elapsed': elapsed,
            'expected': dates[-1]+timedelta(days=interval),
            'reason': 'Median interval from the latest %s ordering days; risk at %.1fx the normal interval.' % (len(dates),late_factor)}


def recommend_categories(peer_categories, owned, minimum_peers=5, minimum_support=3, share=0.4, limit=5):
    """One set per other customer code. No duplicate-order weighting."""
    peers = list(peer_categories)
    if len(peers) < minimum_peers:
        return []
    counts = {}
    for categories in peers:
        for category in set(categories)-set(owned): counts[category] = counts.get(category,0)+1
    ranked = [(key,count,len(peers)) for key,count in counts.items() if count >= minimum_support and count/len(peers) >= share]
    return sorted(ranked,key=lambda row:(-row[1],str(row[0])))[:limit]


def normalize_email(value):
    address = parseaddr(value or '')[1].strip().lower()
    return address if '@' in address and not any(c in address for c in '\r\n') else ''


def is_automatic_mail(message):
    auto = (message.get('Auto-Submitted') or '').strip().lower()
    precedence = (message.get('Precedence') or '').strip().lower()
    return (bool(auto and auto != 'no') or precedence in {'bulk','junk','list'}
            or bool(message.get('X-Autoreply') or message.get('X-Autorespond'))
            or message.get_content_type() == 'multipart/report')


def single_recipient_address(value):
    """Email Draft is one address; do not silently discard extra recipients."""
    from email.utils import getaddresses
    value=(value or '').strip()
    if not value:
        return ''
    addresses=getaddresses([value])
    if '\r' in value or '\n' in value or len(addresses)!=1:
        raise ValueError('Enter one recipient address.')
    address=normalize_email(addresses[0][1])
    if not address:
        raise ValueError('Enter one valid recipient address.')
    return address
