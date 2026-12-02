# Validation report — v0.5.1 / 19.0.3.0.1

PASS: 98 local Python/configuration tests, including actual classification-reader/catalog-import function tests for separate source fields, idempotency, blanks, template fields, normalized text, archived products, field lock, renamed relational labels and unsupported field types.

PASS: Python AST, XML, manifest files, external IDs, model ACLs, custom view fields/inheritance and object-button methods.

Added native Odoo tests for Family/Minor stored custom fields, onchange loading, clearing stale selections, category-specific audience selection and generated-campaign locking. Native Odoo/PostgreSQL suite NOT RUN in this environment. No live deployment performed.

Scope: reference catalog loading, field-change cleanup and generic classification labels. Existing v0.5 features and OrderedSet fix retained. Product/customer/order data is not rewritten by classification loading. A cancelled unsaved form may leave valid reference catalog entries cached.
