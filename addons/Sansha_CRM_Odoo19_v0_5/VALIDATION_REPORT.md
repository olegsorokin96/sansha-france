# Validation report — v0.5 / 19.0.3.0.0

PASS: 90 local tests covering prior workflows, Odoo 19 OrderedSet normalization, work queues, cadence rules, peer recommendation thresholds, email address normalization, auto-reply/bounce identification, company/owner ACL configuration and view-field consistency including custom abstract inheritance.

PASS: Python AST, XML parsing, manifest data files, local external IDs, model ACL references, object-button method references and metadata ondelete policies.

ADDED, NOT RUN: native Odoo 19/PostgreSQL tests for contact-role validation, proposal transitions, forged workflow rejection, known-customer/automatic/unknown incoming mail routing, playbook snapshots and required answers, sample tracking without stock shipments, reassignment, deletion, cadence, recommendation minimums and employee access.

NOT RUN: live installation/upgrade, native ORM suite, mail transport and actual provider connection. Local Odoo/PostgreSQL/Docker runtime is unavailable. No v0.5 source publication, staging deployment or live email sending performed.

Upstream Odoo 19 source checked for mail.thread routing hooks, composer res_ids context, mail.alias fields, outgoing/incoming mail.message types and stock.move schema. Elevation is limited to creating/deleting fixed authorized alias metadata; sales and recommendation queries keep the viewer's record rules.

Sample receipt is never inferred from stock.picking Done. Proposed dates/health and peer support are deterministic rules, not AI predictions or proof of campaign attribution.
