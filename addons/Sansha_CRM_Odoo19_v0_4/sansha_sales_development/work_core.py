"""Pure rules shared by the work queue and its regression tests."""
from datetime import timedelta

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
