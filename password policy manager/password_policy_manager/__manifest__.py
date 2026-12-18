# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
{
    'name': 'Password Policy Manager',
    'version': '19.0.1.0.0',
    'category': 'Administration',
    'summary': 'Password complexity rules, password expiry, expiry reminders, '
               'forced password change, password history and a password '
               'security dashboard.',
    'description': """
Password Policy Manager
=======================

Password security for internal and portal users:

* Password complexity rules: minimum length, uppercase, lowercase, number
  and special character, checked on the server for every new password, with
  a live checklist while typing (signup, reset password, change password
  dialogs, the password change page and, with Portal, /my/security).
* Optional password expiry after N days (disabled after installation).
* Expiry warnings: a reminder page after login and reminder emails N days
  before the password expires (for example 7, 3 and 1 days).
* Forced password change: a user whose password has expired, or whose
  password change was required by an administrator, cannot use Odoo until
  the password is changed.
* Password history: users cannot reuse their last N passwords.
* Administrator force reset (one user or many users at once), with who
  required it and when.
* Password Security dashboard: compliant users, expiring soon, expired,
  reset required, never changed and the compliance percentage.

Every rule is off after installation and can be switched on one by one in
Settings > General Settings > Password Policy.
""",
    'author': 'AGBE India',
    'maintainer': 'AGBE India',
    'license': 'LGPL-3',
    # base_setup: General Settings page; mail: reminder email templates;
    # auth_signup: signup / reset password pages that get the live checklist.
    'depends': ['base_setup', 'mail', 'auth_signup'],
    'data': [
        'security/ir.model.access.csv',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'data/ir_actions_server_data.xml',
        'views/res_users_views.xml',
        'views/res_config_settings_views.xml',
        'views/password_change_templates.xml',
        'views/auth_signup_templates.xml',
        'views/change_password_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'password_policy_manager/static/src/core/**/*',
            'password_policy_manager/static/src/public/**/*',
        ],
        'web.assets_backend': [
            'password_policy_manager/static/src/core/**/*',
            'password_policy_manager/static/src/backend/**/*',
            'password_policy_manager/static/src/dashboard/**/*',
        ],
    },
    'images': ['static/description/banner.png'],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'application': False,
}
