{
    'name': 'Data Remove',
    'version': '19.0.1.25.0',
    'category': 'Tools',
    'summary': 'Remove test/transactional data from a test or training database',
    'description': """
Data Remove
================
Administrator tool to permanently delete test/transactional data
(sales, purchase, inventory, accounting, etc.) from a test or training database.

WARNING: data is deleted directly from the database tables and cannot be undone.
Always take a backup first. Do not use on a production database.
""",
    'author': 'AGBE India Technologies Pvt Ltd',
    'maintainer': 'AGBE India Technologies Pvt Ltd',
    'website': 'https://www.agbeindia.com',
    'license': 'LGPL-3',
    'depends': ['web', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'views/data_remove_history_views.xml',
        'views/data_remove_views.xml',
        'data/ir_cron.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'data_remove/static/src/dashboard/*',
            # dark mode steps only in the dark bundle
            ('remove', 'data_remove/static/src/dashboard/*.dark.scss'),
        ],
        'web.assets_web_dark': [
            'data_remove/static/src/dashboard/*.dark.scss',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
}
