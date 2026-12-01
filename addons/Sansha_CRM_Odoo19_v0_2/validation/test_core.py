"""Run: python3 -m unittest discover -s validation -v"""
import importlib.util
import pathlib
import unittest
from datetime import date, datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD = ROOT / 'sansha_sales_development'
if not MOD.exists():
    MOD = ROOT / 'odoo_addons/sansha_sales_development'
spec = importlib.util.spec_from_file_location('sd_core', MOD / 'core.py')
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class SelectionTests(unittest.TestCase):
    def test_selected_category_purchase_excludes(self):
        self.assertFalse(core.select_customer({1}, {1}, True)[0])

    def test_other_category_does_not_exclude(self):
        self.assertTrue(core.select_customer({1}, {2}, True)[0])

    def test_none_means_none_of_selected(self):
        self.assertFalse(core.select_customer({1, 2}, {2}, True, 'none')[0])

    def test_missing_means_at_least_one(self):
        eligible, missing = core.select_customer({1, 2}, {2}, True, 'missing')
        self.assertTrue(eligible)
        self.assertEqual(missing, {1})

    def test_all_selected_bought(self):
        self.assertFalse(core.select_customer({1, 2}, {1, 2}, True, 'missing')[0])

    def test_active_excludes_no_orders(self):
        self.assertFalse(core.select_customer({1}, set(), False)[0])

    def test_inactive_includes_no_orders(self):
        self.assertTrue(core.select_customer({1}, set(), False, activity='inactive')[0])

    def test_inactive_excludes_buyers(self):
        self.assertFalse(core.select_customer({1}, {2}, True, activity='inactive')[0])

    def test_all_includes_no_orders(self):
        self.assertTrue(core.select_customer({1}, set(), False, activity='all')[0])

    def test_no_category_is_error(self):
        with self.assertRaises(ValueError):
            core.select_customer(set(), set(), True)

    def test_unknown_mode_is_error(self):
        with self.assertRaises(ValueError):
            core.select_customer({1}, set(), True, mode='invalid')


class CodeTests(unittest.TestCase):
    def test_trim_and_case(self):
        self.assertEqual(core.account_key(' wfr123 ', 1), core.account_key('WFR123', 2))

    def test_do_not_remove_meaningful_suffix(self):
        self.assertNotEqual(core.account_key('W123-1', 1), core.account_key('W123', 2))

    def test_blank_codes_not_merged(self):
        self.assertNotEqual(core.account_key('', 1), core.account_key('', 2))

    def test_type_prefixes(self):
        rules = [('W', 'shop'), ('S', 'school'), ('C', 'theatre')]
        for code, expected in [('w01', 'shop'), ('S04', 'school'), ('C99', 'theatre'), ('A12', None)]:
            self.assertEqual(core.classify(code, rules), expected)

    def test_longest_prefix(self):
        self.assertEqual(core.classify('WFR12', [('W', 1), ('WFR', 2)]), 2)

    def test_manual_override(self):
        self.assertEqual(core.classify('W12', [('W', 1)], override=3), 3)

    def test_duplicate_purchase_is_not_lost(self):
        merged = core.merge_sales([
            {'has_sales': True, 'purchased': {1}, 'last': datetime(2026, 9, 1)},
            {'has_sales': True, 'purchased': {2}, 'last': datetime(2026, 11, 1)},
        ])
        self.assertFalse(core.select_customer({1}, merged['purchased'], merged['has_sales'])[0])
        self.assertEqual(merged['last'], datetime(2026, 11, 1))

    def test_unclassified_duplicate_preserves_warning(self):
        merged = core.merge_sales([
            {'has_sales': True, 'purchased': set(), 'last': False, 'unclassified': True},
            {'has_sales': False, 'purchased': set(), 'last': False},
        ])
        self.assertTrue(merged['unclassified'])
        self.assertTrue(merged['has_sales'])


class PeriodAndLanguageTests(unittest.TestCase):
    def test_period_end_exclusive(self):
        start, end = core.period_bounds(date(2026, 8, 1), date(2026, 11, 30))
        self.assertEqual(start, datetime(2026, 8, 1))
        self.assertEqual(end, datetime(2026, 12, 1))

    def test_paris_daylight_saving(self):
        start, end = core.period_bounds(date(2026, 3, 29), date(2026, 3, 29), 'Europe/Paris')
        self.assertEqual((end - start).total_seconds(), 23 * 3600)

    def test_bad_date_order(self):
        with self.assertRaises(ValueError):
            core.period_bounds(date(2026, 12, 1), date(2026, 1, 1))

    def test_country_precedes_default_english(self):
        self.assertEqual(core.language_for('en_US', 'ES'), 'es')

    def test_main_languages(self):
        for code, lang in [('FR', 'fr'), ('IT', 'it'), ('DE', 'de'), ('AT', 'de')]:
            self.assertEqual(core.language_for(None, code), lang)

    def test_small_languages_fallback(self):
        self.assertEqual(core.language_for('lt_LT', 'LT'), 'en')
        self.assertEqual(core.language_for('et_EE', 'EE'), 'en')

    def test_multilingual_country_explicit_preference(self):
        self.assertEqual(core.language_for('fr_BE', 'BE'), 'fr')
        self.assertEqual(core.language_for(None, 'BE'), 'en')


if __name__ == '__main__':
    unittest.main()

class ReportCategoryTests(unittest.TestCase):
    def test_case_variants_share_category(self):
        self.assertEqual(core.normalise_report_text('Soft shoes')[0], core.normalise_report_text('soft shoes')[0])

    def test_spaces_are_normalised(self):
        self.assertEqual(core.normalise_report_text('  couture   leotards ')[0], 'text:couture leotards')

    def test_youth_kept_separate(self):
        self.assertNotEqual(core.normalise_report_text('couture leotards')[0], core.normalise_report_text('couture leotards youth')[0])

    def test_blank_not_a_category(self):
        self.assertEqual(core.normalise_report_text('   '), (None, None))

class NoOrderAudienceTests(unittest.TestCase):
    def test_no_category_required(self):
        self.assertEqual(core.select_customer(set(), set(), False, activity='inactive'), (True, set()))

    def test_any_order_excludes_without_category(self):
        self.assertEqual(core.select_customer(set(), set(), True, activity='inactive'), (False, set()))

    def test_old_category_selection_is_ignored(self):
        self.assertEqual(core.select_customer({1, 2}, set(), False, 'missing', 'inactive'), (True, set()))

    def test_duplicate_order_excludes_entire_code(self):
        row = core.merge_sales([{'has_sales': False, 'purchased': set(), 'last': False},
                                {'has_sales': True, 'purchased': {99}, 'last': datetime(2026, 9, 1)}])
        self.assertFalse(core.select_customer(set(), set(), row['has_sales'], activity='inactive')[0])

    def test_category_modes_still_require_category(self):
        for activity in ('active', 'all'):
            with self.assertRaises(ValueError):
                core.select_customer(set(), set(), False, activity=activity)

    def test_no_order_templates_are_general(self):
        import ast
        tree = ast.parse((ROOT / 'odoo_addons/sansha_sales_development/models/campaign.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'NO_ORDER_TEMPLATES' for t in n.targets))
        templates = ast.literal_eval(node.value)
        self.assertEqual(set(templates), {'en', 'es', 'de', 'it', 'fr'})
        for subject, body in templates.values():
            self.assertTrue(subject and body)
            self.assertNotIn('{categories}', subject + body)
            self.assertNotIn('tights', subject + body)
