# Sansha CRM v0.5.2 — current release

Version 19.0.3.0.2. Fixes purchase summary sorting for False/None/empty display names, grouping quantities by category/UoM identities. Blank product classifications no longer exclude customer accounts. The legacy exclude_unclassified field remains for upgrade compatibility but is ignored and removed from the form. Known selected-category purchases still determine eligibility. Data-quality counts now use distinct account codes.

Re-run Find Customers on an existing open campaign after upgrading to apply the rule. Existing history is preserved. See ../HOTFIX_v0_5_2_RU.md. 115 local checks pass; native Odoo tests are provided but not executed here.

# Sansha CRM v0.5.1 — product classifications

Version 19.0.3.0.1. Automatically loads classification values for Report Category, Family, Minor Category or another supported stored product field. Variant/template sources and char/selection/many2one types use the same existing audience engine. Clears incompatible draft selections on source changes; keeps generated campaign settings locked. Technical field/model IDs are unchanged for upgrade compatibility.

See ../CLASSIFICATION_v0_5_1_RU.md. 98 local checks pass; native Odoo ORM tests added but not executed here.

# Sansha CRM v0.5 — 19.0.3.0.0

Adds buying-cycle risk indicators, same-company/country/type peer category recommendations, native Odoo email composition and existing-thread email routing, organization contact roles, proposal reminders, sample lifecycle tracking and snapshotted conversation playbooks.

Customer/account history remains code-based with company boundaries. Sales record rules apply to financial and peer calculations. Email tracking requires administrator mail-domain/incoming/outgoing configuration; it is not automatic full personal-inbox synchronization. No automatic outbound campaign sequences are sent. A done stock transfer confirms dispatch, not customer receipt.

See ../START_HERE_RU.md and ../FEATURES_v0_5_RU.md for installation, acceptance checks and workflow definitions. 90 local checks pass; native Odoo/PostgreSQL integration tests are provided but have NOT been run in this environment. Stage-test before broader deployment.

Earlier release notes follow for reference; the current validation report supersedes earlier counts.

# Hotfix v0.4.1 — Odoo 19 domain normalization

Version 19.0.2.0.1. Fixes Work Status filters receiving Odoo OrderedSet and Priority equality normalized to in/not in. Handles iterable filter values without treating a string selection key as a sequence of characters. Existing permissions and company scopes are preserved.

63 local tests passed; native Odoo ORM tests added but not executed here. Upgrade the same technical addon; no data deletion required. See ../START_HERE_RU.md.

# Sansha CRM v0.4 — team workspace

Version 19.0.2.0.0. Supersedes v0.3 while keeping the technical addon name and existing campaign records.

Adds team overview with drilldowns and weekly contact results; employee work queue; structured Log Contact and next actions; all-date code-based Sales Order and contact history; recent-contact warnings; explainable priority filter; explicit order attribution; reassignment of pending activities; discount approval records; promises, stock requests and seasonal reminders. Saved campaign scenarios and contact restrictions are intentionally excluded.

No emails are sent automatically. Discount approvals do not change Sales Orders or create coupons. Stock checks do not reserve stock. The daily scheduled check is disabled until configured with an authorized manager user. Existing Sales ACLs and company rules apply to historical orders.

See ../START_HERE_RU.md for installation, employee/manager workflows, metric definitions and staging acceptance steps. See ../VALIDATION_REPORT.md for checks actually run. Native Odoo tests have been added but are not yet executed.

## Earlier release documentation (v0.3)

# Sansha CRM — Odoo 19.0, first test release

Version: `19.0.1.2.0`. This is source code for a native Odoo add-on, not an installed service.

## Included

- Campaigns using **any values of the configured Report Category product field**, or standard Odoo product categories with optional subcategories.
- Custom Report Category field auto-detection by its English label; manual field selection if detection is ambiguous. Supports stored text, selection and many-to-one fields on product variants or templates. No guessed technical field name.
- Customer grouping by **normalised reference code**: trim outer whitespace, uppercase; do not strip suffixes, hyphens or internal characters. Blank codes remain separate commercial accounts.
- Category campaigns use positive confirmed Sales order lines from all same-code commercial customer records, including archived duplicate accounts. No-order campaigns check confirmed Sales Orders themselves, without requiring products or categories. Contact/delivery orders roll up to their commercial account before same-code aggregation.
- W / S / C type rules, configurable additional prefixes and per-contact overrides. Unrecognised prefixes are retained unless a type filter excludes them.
- Countries, salespeople, selected customers, dates and one selected Odoo company per campaign.
- “Bought none of the categories” or “missing at least one”; active customers, no-order accounts, or both.
- One customer follow-up per code per campaign. Recalculation preserves edited drafts, notes, stage and next-contact date.
- Manager and employee roles. Employees can work on their own follow-ups; managers see all permitted-company follow-ups.
- Bulk assignment/transfer updates the standard Salesperson on **all source commercial records in the selected code groups**. Existing Contacts access remains governed by Odoo's standard permissions; this add-on does not hide the rest of Odoo's Contacts application.
- Native chatter, scheduled activities, list/kanban/pivot views and customer-card entry point.
- English interface; English/Spanish/German/Italian/French proposal templates. Country chooses ES/DE/AT/IT/FR; other cases use a supported Odoo contact language or English. Language and draft remain editable. Category names use existing Odoo translations when available; review labels before sending.
- Editable drafts, `.eml` download, explicit **Mark as Sent Manually** with a full text snapshot in internal history.
- Manual “Check New Purchases” identifies a positive new confirmed order in a previously missing category across all source records. This is not marketing attribution and does not prove delivery of an email.

## Not in this release

- No automatic email sending, mailbox synchronisation, reply capture or delivery tracking.
- No automatic scheduled audience refresh/cron. Managers use Find Customers and Check New Purchases. Activities appear in Odoo; reminders follow the existing Odoo configuration.
- POS, invoices, credit notes, stock returns and negative order lines are **not** included in purchase analysis. Zero-quantity lines, quotations, cancelled orders and down payments are excluded. Positive free samples count as category purchases.
- No physical merging, deletion or rewriting of source customers, orders, invoices or accounting entries.
- No cross-company aggregation within a campaign. Shared customers are allowed; orders are restricted to the campaign company.
- No historical category snapshot: classification uses the product's current report/category field. Reclassifying products may change a recalculated audience.
- No full customer-by-category analytical matrix yet. The initial views cover campaign queues and progress by campaign/employee/stage.
- No discount or promo-code generation. Approve commercial terms and edit templates before outreach.

## Install on Odoo.sh staging/development

1. Copy `sansha_sales_development/` into a recognised custom add-ons directory in a **test branch** of the existing Odoo 19 repository. Keep the existing repository layout. Do not copy exports or client data into Git.
2. Push that test branch and let Odoo.sh build. Use a staging database copied from the relevant company so existing custom Report Category fields and sales history are present.
3. Enable developer mode, update the Apps list and install **Sansha CRM**.
4. In developer-mode group settings, grant **Sansha CRM Manager** to the project owner and **Sansha CRM User** to the selected employees. The manager group implies standard Sales administrator access. The employee group implies standard Sales own-document access.
5. Use existing Le Havre 2–8 accounts. This module does not create accounts, passwords, employees or licences. Confirm each account's allowed companies.
6. Go to **Sales Development → Category Campaigns → New**. Choose the company and date range. Start with a small customer subset.
7. Under Report Category, verify the technical field behind the English label. Save the draft campaign and click **Load Report Categories**, then select category values.
8. Review templates and choose **Find Customers**. Inspect duplicate source records, alternate emails, ownership conflicts and missing categories.
9. Assign/transfer selected records; sign in as an employee and check that another employee's follow-ups are inaccessible. Test real logins, not just manager filters.
10. Download email drafts and inspect them locally. Do not send customer outreach during acceptance testing.

## Employee workflow

Open **My Customer Tasks**, open a card, review the recipient and language, edit and save the draft, download it, send through the work mailbox, then use **Mark as Sent Manually**. Select the next-contact date and update the result/note. Completing an activity alone does not close the campaign entry; terminal stages or a detected purchase remove the module activity.

A manually marked sent message records an employee assertion. It is not SMTP evidence. Directly changing the stage to “Sent manually” is blocked so the snapshot action is used.

## Ownership and duplicates

The source canonical record is deterministic: the lowest-ID active commercial account in the code group on first generation. Subsequent refreshes retain that source link. All same-code source accounts contribute purchases. Archived duplicates still contribute history when the group has at least one active account. All-archived groups are not marketed to.

If duplicates have different assigned salespeople, the follow-up flags the conflict and blocks initial outreach until a manager assigns the code. The transfer wizard updates all source accounts; this is a real change to the standard Odoo customer salesperson and affects other Sales screens. Review a small test group first. It does not merge database records.

Different source emails are listed for review. The initial draft uses the canonical customer's email. Selecting/changing a recipient updates the campaign draft only; it does not rewrite the contact email.

Campaign selection settings are frozen after generation. Duplicate the campaign for a new period/category selection. Existing customer history is preserved, rather than relabelled as a different campaign.

## Local checks and Odoo integration tests

From the package root:

```sh
python3 -m unittest discover -s validation -v
python3 validation/validate_package.py
```

In an Odoo 19 test environment with PostgreSQL, run the supplied integration suite, for example:

```sh
odoo-bin -d TEST_DATABASE -i sansha_sales_development --test-enable --test-tags /sansha_sales_development --stop-after-init
```

Adapt the executable, database and add-ons paths to the actual Odoo.sh environment. Reuse normal Odoo.sh build tests where preferred. Integration tests cover duplicate-code purchase history, archived duplicates, child contacts, repeated generation, owner transfer/access, independent campaign state, inclusive period boundaries, report-field text normalisation and quotation exclusion.

**Validation performed before packaging:** pure-rule tests and static Python/XML/manifest/ACL reference checks. **Not performed:** module installation, Odoo view validation, ORM integration suite, PostgreSQL constraints or browser acceptance inside Odoo. No Odoo runtime or database is available in this workspace. The first staging installation is the next required validation step; no production-readiness claim is made.

## Reference documentation

- https://www.odoo.com/documentation/19.0/administration/odoo_sh/first_module.html
- https://www.odoo.com/documentation/19.0/developer/reference/orm.html
- https://www.odoo.com/documentation/19.0/developer/reference/backend/mixins.html
- https://www.odoo.com/documentation/19.0/developer/reference/backend/security.html

## Patch 19.0.1.0.1

Fix the Odoo 19 registry setup failure: `source_field_id` targeting `ir.model.fields` can no longer use `ondelete=restrict`. Both metadata references now explicitly use `set null`; the catalog link is optional so historic category names remain if a source field is removed. Campaign generation still requires a valid source field and selection. Static validation now rejects forbidden deletion policies on links to `ir.model` and `ir.model.fields`.

Replace the existing Python module files on the same staging branch, commit/push and wait for a rebuilt Odoo.sh process before retrying Activate. Uploading data through Import Module is not a substitute for replacing a Python add-on. If the previous install failed, retry Activate after the new code is loaded; if the module is already installed, use Upgrade. Do not edit the database schema manually.

## Release 19.0.1.1.0 — Sansha CRM

- Display name, application menu and custom roles renamed to **Sansha CRM**. Technical module name, database model names and XML IDs are unchanged, preserving existing campaigns and role memberships.
- Original 400×224 Sansha logo supplied by the user is embedded as `static/description/icon.png`, unchanged, for the app icon and campaign header.
- `Activity Scope = No purchases in period` requires **no category or Report Category field**. The category panel is hidden and the selection is independent of category filters. Existing nonempty category values are ignored in this mode.
- No-order audiences use any confirmed Sales Order in the period, including an empty/zero-quantity confirmed order. Quotations, cancelled orders and standalone POS orders still do not count.
- Separate general email fields per language: No-order Email Subject and No-order Email Draft. Default templates do not assume that the customer previously bought from Sansha. Existing empty general-template fields are filled on Find Customers. Already edited opportunity drafts are preserved; use Regenerate Draft when you want to apply the general template to an older entry.
- Check New Purchases detects any new confirmed order for no-order campaigns. Category campaigns retain their category-specific checks.
- Update the existing installed add-on, do not uninstall or create a second technical module. Push the code to the same staging branch, wait for the rebuild and use **Upgrade** in Apps if it has not already upgraded automatically. New template columns require the upgrade.
- Source data and previously generated campaigns are retained. The failed draft campaign shown in the screenshot can be reused after upgrade by selecting No purchases in period and clicking Find Customers with empty categories.

Local checks cover the general/no-category selection rules and all previous category rules. The Odoo integration suite includes empty categories, duplicate orders, quotation exclusion, zero-line confirmed orders, new-order detection and template backfill. These integration tests still require a real Odoo 19 test database; they were not run locally.

## Release 19.0.1.2.0 — campaign cleanup and square icon

Managers can delete any campaign through **Delete Campaign** on its form or **Actions → Delete** in the campaign list. A confirmation is shown. Deleting a campaign permanently removes its follow-up entries and their activities, attachments and communication history through the normal Odoo ORM lifecycle. Source partners, sales orders, invoices and customer-card activities are not deleted. Employees retain no delete permission.

Managers can also delete individual follow-up entries. A later Find Customers run can recreate an individually deleted entry if the customer still meets the audience rules. Use Not suitable for a lasting result within a campaign instead of deleting a follow-up that should remain documented.

Closed campaigns and their follow-ups are hidden by the removable **Open Campaigns** default filter. Remove that filter to inspect historical campaigns; select **Closed Campaigns** if needed. Opening the follow-ups directly from a closed campaign still allows reviewing its history. Closing preserves history; deletion removes it.

The application menu uses a square SVG canvas with 8px padding and an embedded, unchanged copy of the supplied Sansha PNG. This avoids the centre cropping that occurred when the rectangular wordmark was used as a square icon. The wide campaign-header logo remains unchanged.

Upgrade the existing add-on on staging. No records are deleted automatically by this upgrade.
