# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
{
    'name': 'Password Policy Manager - Portal',
    'version': '19.0.1.0.0',
    'category': 'Hidden/Tools',
    'summary': 'Live password checklist on the portal "Security" page.',
    'description': """
Bridge between Password Policy Manager and Portal.

Adds the live password checklist (progress bar and missing rules) to the
"New Password" field of the portal security page (/my/security). The password
itself is checked on the server by Password Policy Manager, with or without
this module.

Note: it installs itself automatically only when Portal or Password Policy
Manager is being installed. On a database where both are already installed,
install it once from Apps.
""",
    'author': 'AGBE India',
    'maintainer': 'AGBE India',
    'license': 'LGPL-3',
    'depends': ['password_policy_manager', 'portal'],
    'data': [
        'views/portal_templates.xml',
    ],
    'auto_install': True,
    'installable': True,
    'application': False,
}
