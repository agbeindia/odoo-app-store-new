# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

PARAM_ENABLED = 'agbe_web_auto_refresh.enabled'
PARAM_INTERVAL = 'agbe_web_auto_refresh.interval'
PARAM_MODEL_SCOPE = 'agbe_web_auto_refresh.model_scope'
PARAM_MODELS = 'agbe_web_auto_refresh.models'
PARAM_NOTIFY = 'agbe_web_auto_refresh.notify_changes'
PARAM_CONFLICT = 'agbe_web_auto_refresh.conflict_alert'
DEFAULT_INTERVAL = 30
MIN_INTERVAL = 5

SCOPE_ALL = 'all'
SCOPE_SELECTED = 'selected'
SCOPE_EXCEPT = 'except'
MODEL_SCOPES = [
    (SCOPE_ALL, "All models"),
    (SCOPE_SELECTED, "Selected models only"),
    (SCOPE_EXCEPT, "All except selected models"),
]
MODEL_DOMAIN = [('transient', '=', False), ('abstract', '=', False)]


def get_auto_refresh_config(env):
    """Return the global auto-refresh settings as a dict.

    Keys: ``enabled``, ``interval``, ``model_scope``, ``models`` (sorted
    technical model names), ``notify_changes`` and ``conflict_alert``.
    Missing parameters mean "enabled, every 30 seconds, all models, both
    notifications on", so the module works right after installation.
    Invalid values fall back to the defaults.
    """
    icp = env['ir.config_parameter'].sudo()
    enabled = icp.get_param(PARAM_ENABLED, 'True') != 'False'
    try:
        interval = int(icp.get_param(PARAM_INTERVAL, DEFAULT_INTERVAL))
    except (TypeError, ValueError):
        interval = DEFAULT_INTERVAL
    if interval < 0:
        interval = DEFAULT_INTERVAL
    scope = icp.get_param(PARAM_MODEL_SCOPE, SCOPE_ALL)
    if scope not in dict(MODEL_SCOPES):
        scope = SCOPE_ALL
    names = icp.get_param(PARAM_MODELS) or ''
    model_names = sorted({name.strip() for name in names.split(',') if name.strip()})
    if scope == SCOPE_ALL:
        model_names = []
    return {
        'enabled': enabled,
        'interval': interval,
        'model_scope': scope,
        'models': model_names,
        'notify_changes': icp.get_param(PARAM_NOTIFY, 'True') != 'False',
        'conflict_alert': icp.get_param(PARAM_CONFLICT, 'True') != 'False',
    }


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Stored by hand in get_values/set_values: with ``config_parameter=``
    # Odoo deletes the parameter for False/0, and both are valid values here.
    auto_refresh_enabled = fields.Boolean(string="Auto Refresh Views")
    auto_refresh_interval = fields.Integer(
        string="Refresh Interval (seconds)",
        help="How often open views reload their data. 0 = refresh when the "
             "user comes back to the browser tab, and every 5 seconds while "
             "the tab is visible.",
    )
    auto_refresh_model_scope = fields.Selection(
        MODEL_SCOPES,
        string="Apply To",
        default=SCOPE_ALL,
        help="Which models are refreshed automatically.",
    )
    # Saved as technical model names (not ids) so the setting survives a
    # database copy or a module reinstall.
    auto_refresh_model_ids = fields.Many2many(
        'ir.model',
        relation='agbe_web_auto_refresh_settings_model_rel',
        column1='settings_id',
        column2='model_id',
        string="Auto Refresh Models",
        domain=MODEL_DOMAIN,
    )

    auto_refresh_notify_changes = fields.Boolean(
        string="Change Notifications",
        help="Show a green notification (top right) listing what changed "
             "after an automatic refresh of a list, kanban or form view.",
    )
    auto_refresh_conflict_alert = fields.Boolean(
        string="Edit Conflict Alert",
        help="Warn a user editing a form when someone else saves the same "
             "record, and ask before overwriting it.",
    )

    @api.constrains('auto_refresh_interval')
    def _check_auto_refresh_interval(self):
        for settings in self:
            interval = settings.auto_refresh_interval
            if interval < 0 or 0 < interval < MIN_INTERVAL:
                raise ValidationError(_(
                    "The refresh interval must be 0 or at least %(min)s seconds.",
                    min=MIN_INTERVAL,
                ))

    @api.constrains('auto_refresh_enabled', 'auto_refresh_model_scope', 'auto_refresh_model_ids')
    def _check_auto_refresh_models(self):
        for settings in self:
            if (settings.auto_refresh_enabled
                    and settings.auto_refresh_model_scope == SCOPE_SELECTED
                    and not settings.auto_refresh_model_ids):
                raise ValidationError(_(
                    "Select at least one model to refresh, or apply Auto Refresh to all models."
                ))

    @api.model
    def get_values(self):
        res = super().get_values()
        config = get_auto_refresh_config(self.env)
        model_ids = []
        if config['models']:
            model_ids = self.env['ir.model'].sudo().search(
                [('model', 'in', config['models'])]
            ).ids
        res.update(
            auto_refresh_enabled=config['enabled'],
            auto_refresh_interval=config['interval'],
            auto_refresh_model_scope=config['model_scope'],
            auto_refresh_model_ids=[(6, 0, model_ids)],
            auto_refresh_notify_changes=config['notify_changes'],
            auto_refresh_conflict_alert=config['conflict_alert'],
        )
        return res

    def set_values(self):
        super().set_values()
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_ENABLED, str(bool(self.auto_refresh_enabled)))
        icp.set_param(PARAM_INTERVAL, str(self.auto_refresh_interval))
        scope = self.auto_refresh_model_scope or SCOPE_ALL
        icp.set_param(PARAM_MODEL_SCOPE, scope)
        names = [] if scope == SCOPE_ALL else sorted(self.auto_refresh_model_ids.mapped('model'))
        icp.set_param(PARAM_MODELS, ','.join(names))
        icp.set_param(PARAM_NOTIFY, str(bool(self.auto_refresh_notify_changes)))
        icp.set_param(PARAM_CONFLICT, str(bool(self.auto_refresh_conflict_alert)))
