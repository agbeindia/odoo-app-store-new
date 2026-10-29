# -*- coding: utf-8 -*-
{
    'name': 'Login Page Designer | Login Alignment & Background Image, Color, URL',
    'version': '19.0.1.0.0',
    'author': 'Agbe India',
    'category': 'Extra Tools',
    'summary': 'Choose where the login form sits, set the login page background from a colour, '
               'an uploaded image or an image URL, and style the login card.',
    'description': """
Login Page Designer
===================

Change the look of the Odoo login page from General Settings, with no code.

Key Features
------------
* **Login alignment** - Default, Left, Middle or Right
* **Background colour** - pick a colour with the colour picker
* **Background image** - upload a picture from your computer
* **Background image URL** - use a picture from a web address
* **Card style** - Frosted Glass or Dark, with Rounded or Sharp corners
* **Accent colour** - your brand colour by default, or choose another
* **Welcome text** - an optional title and message above the form
* **Logo and footer link** - show or hide the company logo and the "Manage Databases" link
* **Your logo, full size** - a roomy login box that shows the company logo large and sharp
* **Fits the window** - no scrolling on laptop-size screens, and a two-column card on phones held sideways
* **Fast and steady** - the logo comes with the page and the background picture never holds up the login form
* **Applies right after saving** - also on the sign-up and reset-password pages
* **Works with Website, Community and Enterprise** - Odoo 18 and 19
* **Lightweight** - one small stylesheet, no JavaScript
""",
    'website': 'https://apps.odoo.com/apps/browse?repo_maintainer_id=512936',
    'license': 'LGPL-3',
    'depends': ['web', 'base_setup'],
    'data': [
        'views/res_config_settings_views.xml',
        'views/login_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'sm_login_designer/static/src/css/login_designer.css',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
}
