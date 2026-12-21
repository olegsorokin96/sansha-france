{
    'name': 'Sansha CRM',
    'version': '19.0.4.2.0',
    'summary': 'Category campaigns, customer ownership and employee follow-up',
    'category': 'Sales/CRM',
    'author': 'Sansha',
    'license': 'LGPL-3',
    'depends': ['crm', 'sale_management', 'mail', 'sale_stock'],
    'data': [
        'security/groups.xml', 'security/ir.model.access.csv', 'security/rules.xml',
        'data/customer_types.xml', 'data/playbooks.xml',
        'views/customer_type_views.xml', 'views/campaign_views.xml',
        'views/opportunity_views.xml', 'wizard/assignment_views.xml',
        'views/partner_views.xml', 'views/sales_tools_views.xml', 'views/work_views.xml', 'views/dashboard_views.xml',
        'wizard/contact_views.xml', 'data/inactivity_cron.xml', 'data/work_cron.xml', 'views/menus.xml', 'views/inactivity_views.xml',
    ],
    'application': True,
    'installable': True,
}
