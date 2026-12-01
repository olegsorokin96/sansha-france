# Validation report

Release: 19.0.1.1.0

Local pure-rule tests: 36 passed.
Static package checks: passed.
Logo: byte-for-byte identical to the supplied 400x224 PNG.
Odoo/PostgreSQL installation and the integration suite: NOT RUN.
No live database was modified.

## /Library/Developer/CommandLineTools/usr/bin/python3 -m unittest discover -s validation -v

```text
test_blank_codes_not_merged (test_core.CodeTests) ... ok
test_do_not_remove_meaningful_suffix (test_core.CodeTests) ... ok
test_duplicate_purchase_is_not_lost (test_core.CodeTests) ... ok
test_longest_prefix (test_core.CodeTests) ... ok
test_manual_override (test_core.CodeTests) ... ok
test_trim_and_case (test_core.CodeTests) ... ok
test_type_prefixes (test_core.CodeTests) ... ok
test_unclassified_duplicate_preserves_warning (test_core.CodeTests) ... ok
test_any_order_excludes_without_category (test_core.NoOrderAudienceTests) ... ok
test_category_modes_still_require_category (test_core.NoOrderAudienceTests) ... ok
test_duplicate_order_excludes_entire_code (test_core.NoOrderAudienceTests) ... ok
test_no_category_required (test_core.NoOrderAudienceTests) ... ok
test_no_order_templates_are_general (test_core.NoOrderAudienceTests) ... ok
test_old_category_selection_is_ignored (test_core.NoOrderAudienceTests) ... ok
test_bad_date_order (test_core.PeriodAndLanguageTests) ... ok
test_country_precedes_default_english (test_core.PeriodAndLanguageTests) ... ok
test_main_languages (test_core.PeriodAndLanguageTests) ... ok
test_multilingual_country_explicit_preference (test_core.PeriodAndLanguageTests) ... ok
test_paris_daylight_saving (test_core.PeriodAndLanguageTests) ... ok
test_period_end_exclusive (test_core.PeriodAndLanguageTests) ... ok
test_small_languages_fallback (test_core.PeriodAndLanguageTests) ... ok
test_blank_not_a_category (test_core.ReportCategoryTests) ... ok
test_case_variants_share_category (test_core.ReportCategoryTests) ... ok
test_spaces_are_normalised (test_core.ReportCategoryTests) ... ok
test_youth_kept_separate (test_core.ReportCategoryTests) ... ok
test_active_excludes_no_orders (test_core.SelectionTests) ... ok
test_all_includes_no_orders (test_core.SelectionTests) ... ok
test_all_selected_bought (test_core.SelectionTests) ... ok
test_inactive_excludes_buyers (test_core.SelectionTests) ... ok
test_inactive_includes_no_orders (test_core.SelectionTests) ... ok
test_missing_means_at_least_one (test_core.SelectionTests) ... ok
test_no_category_is_error (test_core.SelectionTests) ... ok
test_none_means_none_of_selected (test_core.SelectionTests) ... ok
test_other_category_does_not_exclude (test_core.SelectionTests) ... ok
test_selected_category_purchase_excludes (test_core.SelectionTests) ... ok
test_unknown_mode_is_error (test_core.SelectionTests) ... ok

----------------------------------------------------------------------
Ran 36 tests in 0.005s

OK
```

## /Library/Developer/CommandLineTools/usr/bin/python3 validation/validate_package.py

```text
PASS: Python syntax, XML parse, manifest files, local IDs, ACL model references and object buttons; metadata deletion policies
Models: sansha.crm.assignment, sansha.crm.campaign, sansha.crm.opportunity, sansha.crm.template, sansha.customer.type, sansha.report.category
Odoo installation/integration tests: NOT RUN (runtime unavailable locally)
```
