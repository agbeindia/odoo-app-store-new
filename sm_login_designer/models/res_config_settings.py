# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .login_design import DEFAULTS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # The values live in one JSON system parameter (see sm.login.design) rather
    # than in ``config_parameter`` fields: those cannot store an empty value or
    # ``False`` for a setting whose default is not empty / ``True``.
    sm_login_alignment = fields.Selection(
        [
            ('default', "Default"),
            ('left', "Left"),
            ('middle', "Middle"),
            ('right', "Right"),
        ],
        string="Login Page Alignment",
    )
    sm_login_bg_type = fields.Selection(
        [
            ('default', "Default"),
            ('color', "Color Picker"),
            ('image', "Image"),
            ('url', "Image URL"),
        ],
        string="Background Type",
    )
    sm_login_bg_color = fields.Char(string="Background Color")
    sm_login_bg_image = fields.Binary(string="Background Image")
    sm_login_bg_url = fields.Char(string="Background Image URL")

    sm_login_card_style = fields.Selection(
        [
            ('glass', "Frosted Glass"),
            ('dark', "Dark"),
        ],
        string="Card Style",
    )
    sm_login_radius = fields.Selection(
        [
            ('rounded', "Rounded"),
            ('sharp', "Sharp"),
        ],
        string="Corner Style",
    )
    sm_login_accent_custom = fields.Boolean(string="Custom Accent Color")
    sm_login_accent = fields.Char(string="Accent Color")
    sm_login_headline = fields.Char(string="Welcome Title")
    sm_login_tagline = fields.Char(string="Welcome Message")
    sm_login_show_logo = fields.Boolean(string="Show Company Logo")
    sm_login_hide_db_manager = fields.Boolean(string="Hide 'Manage Databases' Link")

    @api.model
    def get_values(self):
        res = super().get_values()
        design = self.env['sm.login.design']
        for key, value in design._get_settings().items():
            res['sm_login_' + key] = value
        attachment = design._get_background_attachment()
        res['sm_login_bg_image'] = attachment.datas if attachment else False
        return res

    def set_values(self):
        super().set_values()
        design = self.env['sm.login.design']
        design._set_settings({key: self['sm_login_' + key] for key in DEFAULTS})
        design._set_background_image(self.sm_login_bg_image)
