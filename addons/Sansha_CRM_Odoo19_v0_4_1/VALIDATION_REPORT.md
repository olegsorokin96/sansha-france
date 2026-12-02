# Validation report — v0.4.1 / 19.0.2.0.1

- PASS: 63 local Python/configuration regression tests.
- PASS: actual work-status and priority search callback functions, tested with the unchanged upstream Odoo 19 OrderedSet class from odoo/tools/misc.py. Covers positive/negative membership, scalar equality, empty collections, list/tuple/set/frozenset/generator values, false selection values and numeric priority ranges.
- PASS: Python AST, XML, manifest files, local external IDs, model ACLs, custom view fields and object-button methods.
- Added native Odoo ORM tests invoking search domains that are normalized by the domain optimizer, including OrderedSet membership and numeric equality.
- NOT RUN: full installation/upgrade/native ORM tests on Odoo/PostgreSQL. No staging deployment performed here.

Fix scope: filter value normalization and numeric priority membership. No customer/campaign/order deletion or schema migration. Full v0.4 features retained.
