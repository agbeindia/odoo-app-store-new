# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
{
    'name': 'Invoice Due Soon Reminder',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Automatically email customers a few days before their '
               'invoices are due, and get paid on time.',
    'description': """
Invoice Due Soon Reminder
=========================

Stop chasing payments by hand: customers are reminded before the due date,
while the invoice is still current.

* One setting: how many days before the due date customers are reminded
  (Invoicing > Configuration > Settings > Payment Reminders).
* A daily scheduled action emails every posted, unpaid or partially paid
  customer invoice falling due in that window.
* One reminder per invoice and due date. A new reminder is sent only if the
  due date is moved later. Paid invoices, customers without email and
  invoices payable immediately are skipped.
* Editable email template with the amount still due, the due date and the
  payment reference. The invoice PDF is attached when it was already
  generated.
* Every reminder is logged in the invoice chatter. Filter "Due Reminder
  Sent" and an optional list column show what was sent.
* "Send Due Soon Reminder" action to remind selected invoices right away.
* Disabled after installation: nothing is sent until you turn it on.
""",
    'author': 'AGBE India',
    'maintainer': 'AGBE India',
    'website': 'https://www.agbeindia.com',
    'license': 'LGPL-3',
    'depends': ['account', 'mail'],
    'data': [
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'data/ir_actions_server_data.xml',
        'views/res_config_settings_views.xml',
        'views/account_move_views.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
}
