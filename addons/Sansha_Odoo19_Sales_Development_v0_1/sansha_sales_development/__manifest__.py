{
    'name': 'Sansha Sales Development',
    'version': '19.0.1.0.0',
    'summary': 'Category campaigns, customer ownership and employee follow-up',
    'category': 'Sales/CRM',
    'author': 'Sansha',
    'license': 'LGPL-3',
    'depends': ['crm', 'sale_management', 'mail'],
    'data': [
        'security/groups.xml', 'security/ir.model.access.csv', 'security/rules.xml',
        'data/customer_types.xml',
        'views/customer_type_views.xml', 'views/campaign_views.xml',
        'views/opportunity_views.xml', 'wizard/assignment_views.xml',
        'views/partner_views.xml', 'views/menus.xml',
    ],
    'application': True,
    'installable': True,
}
