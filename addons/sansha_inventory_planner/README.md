# Sansha Inventory Planner — Odoo 19 — v1.0

Standalone European purchasing and stock analysis app. No CRM or Manufacturing dependency.

## Install on Odoo.sh
1. Extract the archive and commit `sansha_inventory_planner` into the repository addons directory.
2. Deploy to a staging branch first. Update Apps List, search Sansha Inventory Planner and install.
3. In Settings > Users assign the group **Sansha Inventory Planner** to the planning team (developer mode if needed). The group implies Inventory User access.
4. Open Sansha Planner > Inventory Plans > New. Choose warehouse, historical dates and horizon. Click Calculate Plan.

Company logo is read from the selected company's Odoo settings. The app displays it with the English subtitle Inventory Planner. The launcher icon is a neutral SP monogram, not a reconstruction of the Sansha logo.

## Horizons
30 / 60 / 90 days; 3 / 6 / 9 calendar months; 1 year; arbitrary positive day count; arbitrary future end date. Historical date range is independent. Horizon starts today; end date is exclusive. Results are saved snapshots. Parameter changes mark them Draft until recalculated.

## Sales and stocks
Completed customer deliveries less completed customer returns; actual movement date; all stock units converted to product UoM. POS customer deliveries count too; quotations and unfulfilled orders do not count as historical sales. Historical source is stock movements, not revenue or order creation dates. This avoids counting multi-step internal movements twice. All confirmed boundary outgoing (not just sales) affect future stock. No stock history correction, seasonality or promotion uplift in v1.

- On Hand: balance = current on hand - expected demand.
- On Hand + Incoming: balance = on hand + dated incoming - expected demand.
- Forecasted: balance = on hand + dated incoming - max(expected demand, confirmed outgoing).
- To order = positive shortage rounded up to stock UoM precision.
- Projected excess = positive closing balance, not a statement that all units should be liquidated.

Forecasted mode assumes outgoing customer demand is already part of extrapolated demand. It is an aggregate approximation; a dated demand consumption engine is outside v1. Open overdue moves are included. A late incoming shipment can leave a shortage earlier in the horizon even when closing stock is sufficient. Reservations are not subtracted a second time. No lead time, MOQ or packing multiple optimization yet. No-sales items with stock are flagged for review; do not infer missing demand automatically.

Discount suggestions require positive projected excess and no purchase need. Editable on-hand cover thresholds default to 180/270/365 days for 20/30/50%. With no positive net sales, default is Review only. Suggestions do not publish or change prices. Estimated costs use product standard_price in company currency, not landed supplier RFQ cost.

## Access and boundaries
Each plan is for one company and warehouse. Global company record rules apply to plans and lines. No sudo is used. Team members with group access can edit/delete plans in their allowed companies. Does not create purchases, transfer stock or change prices. Existing Odoo data remains unchanged.

## Verification
Python syntax, XML parsing, manifest/security reference checks and standalone calculation cases can be run without Odoo. Odoo transaction tests are included for a staging installation with `--test-enable --test-tags /sansha_inventory_planner`. No live Odoo installation was available during packaging: actual installation and UI behaviour still require staging validation.

## v1.1 — Excel and factory order
- Upgrade existing module (Apps > Sansha Inventory Planner > Upgrade), do not uninstall.
- Recalculate existing plans after upgrading to populate new snapshot fields.
- Category Mapping: select existing Family, Report Category and Minor Category fields from product.product or product.template. Until configured, these columns are blank. A field being empty on a product also gives a blank. The module does not invent categories.
- Price = product sales price with variant extras, not a customer pricelist. Cost = company product cost. Both are captured when calculating.
- Download Excel exports all saved result rows, not just the current page. Includes Inventory Analysis, Factory Order and Plan Details.
- Factory Order tab / Search Results: edit Factory order qty and Factory note. Positive quantities only are included in the factory file. Recalculation resets edits. No order is sent and no Odoo purchase order is created.
- Download Factory Order is a separate workbook without internal cost and retail prices; it contains SKU, Product, Family, Report Category, Minor Category, Unit, Order qty and Notes, plus plan metadata.
- Search Results provides full-size list search, filters and category grouping. Export buttons always use the whole plan regardless of list filters.
- XLSX text is explicitly written as text to preserve SKU leading zeros and avoid interpreting text as formulas.
- Python dependency: xlsxwriter (normally available in the Odoo environment). No report_xlsx addon needed.

## v1.2 — Complete SKU coverage
All tracked stock product variants in the selected company scope (shared products plus company products) now generate a line, including zero sales and zero stock. Services and non-stock-tracked goods are intentionally excluded. Category / Specific SKUs filters still narrow the scope when selected. Include archived SKUs defaults to enabled for new plans; enable it explicitly on older plans if needed. Archived results are marked in the full Excel and can be filtered in Search Results. Existing factory draft workflow is unchanged: review quantities, particularly archived items, before exporting. Calculation Details shows Analyzed SKUs, which equals saved result lines after recalculation.

## v1.3 — Category detection and Excel formatting
Existing category fields auto-resolve by exact normalized English label (Family, Report Category / Reporting Category, Minor Category) or matching technical name, including common x_studio fields. Direct product/template sources take priority over product.category sources. Ambiguous matches require explicit Category Mapping. Nothing is guessed from category hierarchy. Missing mappings now produce a clear message instead of silently exporting blank columns. Empty values on mapped products stay blank.

After Upgrade, open the existing calculated plan and click Refresh Categories, or download Excel (refreshes categories too). Factory quantities and notes are preserved. If the mapping cannot resolve, choose the actual source fields under Category Mapping. After changing mappings, click Refresh Categories; quantity calculations and factory edits remain intact.

Excel: whole quantity values use #,##0, fractional values use General without forced decimal separators; numeric values are unchanged. Cost/Price keep two decimals. Only header rows are frozen; columns A/B scroll normally in both data sheets.

## v1.4 — Variant Name after SKU
Odoo lists and both Excel tables show Name immediately after SKU. The source is product.product.name (the actual Name field on Product Variants), not display_name with its [SKU] prefix. The name is read live through the result line's variant relation, so an existing plan can be exported after Upgrade without recalculating quantities or resetting factory edits. Other columns and quantity calculations are unchanged.
