# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import fields

from . import controllers
from . import models
from .models.res_users import PARAM_EXPIRY_START


def _post_init_hook(env):
    """Remember when the module was installed.

    Used as the start of the expiry period for users who never changed their
    password while the module was installed (see ``_password_expiry_base``).
    Enabling expiry in the settings moves it to that moment.
    """
    env['ir.config_parameter'].sudo().set_param(
        PARAM_EXPIRY_START, fields.Datetime.to_string(fields.Datetime.now()))

