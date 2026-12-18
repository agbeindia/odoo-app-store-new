# -*- coding: utf-8 -*-
from . import models


def _uninstall_hook(env):
    """Remove the module's system parameters, so a later reinstall starts
    from the defaults and no settings are left behind."""
    env['ir.config_parameter'].sudo().search([('key', '=like', 'web_auto_refresh.%')]).unlink()
