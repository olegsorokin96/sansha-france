# Input structure review

Product variants: 71,522
Contact export rows: 43,481
Distinct nonblank report-category labels: 78; ignoring case and outer/repeated spaces: 76.
Distinct labels in the separate Category column: 359.
Product variants with blank Report Category: 44.
Contact rows with a code: 5,643.
Repeated normalised nonblank reference codes: 111.

These are counts of export rows, not a count of unique customer organisations. Duplicate codes must be grouped. Contacts without a code must not all be merged. The XLSX export does not supply the technical name/type of Report Category; the module discovers/selects it from Odoo metadata.

Files reviewed: Contact (res.partner) (26).xlsx; Product Variant (product.product) - 2026-12-01T154554.337.xlsx.

The archive intentionally contains no original contact/product exports, contact emails, telephone numbers, avatars, prices or stock data. It reads the live test database after installation.
