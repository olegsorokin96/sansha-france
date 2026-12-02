{
    'name': 'Sansha Inventory Planner',
    'version': '19.0.1.0.0',
    'summary': 'Purchase planning and excess stock recommendations by SKU',
    'author': 'Sansha',
    'license': 'LGPL-3',
    'category': 'Inventory/Inventory',
    'depends': ['stock', 'sale_stock', 'purchase_stock'],
    'data': ['security/security.xml', 'security/ir.model.access.csv', 'views/planner_views.xml'],
    'application': True,
    'installable': True,
}
