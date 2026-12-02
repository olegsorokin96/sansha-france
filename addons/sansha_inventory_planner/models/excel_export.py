"""XLSX writer for saved planning snapshots (no Odoo runtime needed)."""
from io import BytesIO
import xlsxwriter

ANALYSIS_COLUMNS = [
    ('SKU', 'sku', 24), ('Product', 'product', 52), ('Family', 'family', 22),
    ('Report Category', 'report_category', 24), ('Minor Category', 'minor_category', 24),
    ('Cost', 'cost', 14), ('Price', 'price', 14), ('Unit', 'unit', 12),
    ('Net sold', 'sold', 15), ('On Hand', 'on_hand', 15), ('Incoming', 'incoming', 15),
    ('Outgoing', 'outgoing', 15), ('Forecasted', 'forecasted', 15),
    ('Expected demand', 'demand', 19), ('To order', 'to_order', 16),
    ('Factory order qty', 'factory_qty', 20), ('Projected excess', 'excess', 20),
    ('Suggested discount (%)', 'discount', 24), ('Status', 'status', 30), ('Archived SKU', 'archived', 16), ('Factory note', 'note', 40)]
FACTORY_COLUMNS = [
    ('SKU', 'sku', 24), ('Product', 'product', 52), ('Family', 'family', 22),
    ('Report Category', 'report_category', 24), ('Minor Category', 'minor_category', 24),
    ('Unit', 'unit', 12), ('Order qty', 'factory_qty', 16), ('Notes', 'note', 40)]


def build_workbook(rows, metadata, factory_only=False):
    output = BytesIO()
    workbook = xlsxwriter.Workbook(output, {'in_memory': True,
        'strings_to_formulas': False, 'strings_to_urls': False})
    workbook.set_properties({'title': 'Sansha Inventory Planner', 'company': 'Sansha'})
    title = workbook.add_format({'font_name': 'Arial', 'font_size': 14, 'bold': True})
    header = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'bold': True,
        'bg_color': '#192334', 'font_color': '#FFFFFF', 'text_wrap': True, 'valign': 'vcenter'})
    text = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'valign': 'vcenter'})
    quantity = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'num_format': '#,##0', 'valign': 'vcenter'})
    fractional = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'num_format': 'General', 'valign': 'vcenter'})
    editable_fractional = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'num_format': 'General', 'font_color': '#0000FF', 'valign': 'vcenter'})
    money = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'num_format': '#,##0.00', 'valign': 'vcenter'})
    editable = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'num_format': '#,##0', 'font_color': '#0000FF', 'valign': 'vcenter'})
    labels = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'bold': True, 'valign': 'vcenter'})

    def table(name, data, columns):
        sheet = workbook.add_worksheet(name)
        sheet.hide_gridlines(2)
        sheet.set_default_row(15)
        sheet.write_string(1, 0, 'SANSHA | ' + name, title)
        sheet.write_string(2, 0, 'Plan: ' + metadata.get('Plan', ''), text)
        for col, (label, key, width) in enumerate(columns):
            sheet.set_column(col, col, width)
            sheet.write_string(4, col, label, header)
        sheet.set_row(4, 30)
        for row_idx, row in enumerate(data, 5):
            for col, (_, key, _) in enumerate(columns):
                value = row.get(key, '')
                if isinstance(value, (int, float)):
                    if key in ('cost', 'price'):
                        fmt = money
                    elif key == 'factory_qty':
                        fmt = editable if float(value).is_integer() else editable_fractional
                    else:
                        fmt = quantity if float(value).is_integer() else fractional
                    sheet.write_number(row_idx, col, value, fmt)
                else:
                    # Explicit string writes preserve leading zeros and neutralise formulas.
                    sheet.write_string(row_idx, col, str(value or ''), text)
        last = 4 + len(data)
        sheet.autofilter(4, 0, last, len(columns) - 1)
        sheet.freeze_panes(5, 0)
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(4)
        sheet.print_area(0, 0, max(last, 5), len(columns) - 1)
        sheet.set_footer('&LConfidential — Sansha&CPage &P of &N')
        if data and name == 'Factory Order':
            col = next(i for i, (_, key, _) in enumerate(columns) if key == 'factory_qty')
            sheet.data_validation(5, col, last, col, {'validate': 'decimal', 'criteria': '>=', 'value': 0})
        return sheet

    if not factory_only:
        table('Inventory Analysis', rows, ANALYSIS_COLUMNS)
    factory_rows = [row for row in rows if row['factory_qty'] > 0]
    table('Factory Order', factory_rows, FACTORY_COLUMNS)
    settings = workbook.add_worksheet('Plan Details')
    settings.hide_gridlines(2)
    settings.set_column(0, 0, 31)
    settings.set_column(1, 1, 100)
    settings.write_string(1, 0, 'SANSHA | Plan Details', title)
    for i, (key, value) in enumerate(metadata.items(), 4):
        settings.write_string(i, 0, key, labels)
        settings.write_string(i, 1, str(value), text)
    row = 5 + len(metadata)
    notes = [
        'All saved result rows are exported, regardless of the visible Odoo page or list filters.',
        'Factory Order is a draft for review; no purchase order is created or sent.',
        'Factory quantities default to To order; edit quantities and notes in Odoo before export or in Excel after export.',
        'Cost is company product cost. Price is the product sales price, not a negotiated supplier or customer pricelist price.',
        'Category fields are resolved before export. Blank category values mean that the mapped source field is empty on that product.',
        'Forecasted mode: On Hand + Incoming - max(Expected demand, Outgoing).',
        'Special orders remain in historical sales. Sales history is completed customer deliveries less returns.',
        'Factory Order deliberately omits internal cost and retail price. They appear in Inventory Analysis.',
        'Projected excess is closing stock above estimated demand, not automatically a liquidation quantity.',
    ]
    for note in notes:
        settings.write_string(row, 0, note, text)
        row += 1
    workbook.close()
    return output.getvalue()
