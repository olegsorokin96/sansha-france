# Validation report — v0.5.2 / 19.0.3.0.2

PASS: 115 local Python/configuration regression tests.

Added purchase-summary cases: False category/UoM, both missing, None/blank labels, stable textual ordering, generators, quantity preservation and isolation of different category/UoM IDs with identical names.

Added blank-classification cases: unknown-only purchases remain eligible in active scope, selected known purchases still exclude in none mode, duplicate known purchases override unknown duplicate data, partial-category mode unchanged, no-purchase scope unchanged, legacy exclusion flag absent from generator and checkbox absent from form.

PASS: Python AST, XML, manifest files, local external IDs, model ACLs, custom view fields and object-button methods.

ADDED, NOT RUN: native Odoo/PostgreSQL tests for False category display names/HTML escaping, Family blank inclusion with legacy flag True and Minor known-purchase exclusion with blank lines on another duplicate.

Full Odoo installation/upgrade/integration tests NOT RUN (runtime unavailable). No live deployment, live campaign regeneration or email sending performed. Re-run Find Customers after upgrading the staging module to apply the new selection rule to an existing campaign.
