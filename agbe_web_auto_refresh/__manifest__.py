# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
{
    'name': 'Auto Refresh Views',
    'version': '19.0.1.0.0',
    'category': 'Productivity',
    'summary': 'Keep open Odoo screens up to date: soft-refresh views at a set '
               'interval, show what changed and who changed it, and warn before '
               'saving over a colleague\'s change.',
    'description': """
Auto Refresh Views
==================

Open screens show the latest data without pressing F5.

* Soft refresh of Form, List, Kanban, Calendar, Graph and Pivot views: only
  the current view re-reads its data. Filters, group by, sorting, open groups
  and the current page are kept.
* Change notifications: after a refresh, a green notification lists what
  changed (e.g. "Unit Price 4,500.00 -> 4,950.00") and who saved it.
* Edit conflict alert: when someone saves a record you are editing, a warning
  shows their changes and offers "Show latest" or "Keep mine and save".
  Saving asks first if the record changed meanwhile.
* Never loses work: no refresh while a form has unsaved changes, a list line
  is being edited, a kanban quick-create is open, records are selected, a
  dialog or dropdown is open, or the cursor is in an input field.
* Hidden browser tabs are not refreshed.
* Settings > General Settings > Auto Refresh: on/off, interval (default 30
  seconds; 0 = on tab return and every 5 seconds), which models (all,
  selected only, all except selected), and the two notification options.
""",
    'author': 'AGBE India',
    'license': 'LGPL-3',
    'depends': ['web', 'base_setup'],
    'data': [
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'agbe_web_auto_refresh/static/src/*.js',
        ],
        # Graph and Pivot are lazy-loaded in Odoo 19: patch them there.
        'web.assets_backend_lazy': [
            'agbe_web_auto_refresh/static/src/lazy/*.js',
        ],
        'web.assets_unit_tests': [
            'agbe_web_auto_refresh/static/tests/**/*',
        ],
    },
    'images': ['static/description/banner.png'],
    'maintainer': 'AGBE India',
    'uninstall_hook': '_uninstall_hook',
    'installable': True,
    'application': False,
}
