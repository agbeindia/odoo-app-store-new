# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import api, models

from .res_config_settings import get_auto_refresh_config


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @api.model
    def _get_auto_refresh_session_values(self):
        """Settings sent to the web client; None for non-internal users."""
        if not self.env.user._is_internal():
            return None
        return get_auto_refresh_config(self.env)

    def session_info(self):
        res = super().session_info()
        values = self._get_auto_refresh_session_values()
        if values is not None:
            res['auto_refresh'] = values
        return res
