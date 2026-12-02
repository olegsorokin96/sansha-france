# Validation report — v0.4 / 19.0.2.0.0

- PASS: 49 pure Python, configuration and view-field regression checks.
- PASS: Python AST parse, XML parse, manifest files, local external IDs, model ACLs and object-button methods.
- Added native Odoo/PostgreSQL tests for all-date duplicate order history, contact authorship and immutability, next calls, completion ownership, cross-campaign warnings, attribution, discount authorization, assignment, deletion and manager reporting.
- NOT RUN: native Odoo installation, upgrade and ORM integration tests. This machine has no Odoo/PostgreSQL/Docker runtime. A proposed isolated GitHub Actions run was blocked before publishing the new source by automatic approval review. No v0.4 source was published and no staging or production deployment performed.
- Odoo 19 upstream source checked for Sale Order Line UoM field, activity scheduling/completion APIs and non-stored Many2many relations.

This is a demo package for staging validation, not a claim of production readiness. See START_HERE_RU.md for the acceptance checklist and reporting definitions.
