# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .password_complexity import (
    DEFAULT_MIN_LENGTH,
    PARAM_COMPLEXITY_ENABLED,
    PARAM_MIN_LENGTH,
    PARAM_REQUIRE_LOWERCASE,
    PARAM_REQUIRE_NUMBER,
    PARAM_REQUIRE_SPECIAL,
    PARAM_REQUIRE_UPPERCASE,
)
from .res_users import (
    DEFAULT_EXPIRY_DAYS,
    DEFAULT_HISTORY_COUNT,
    DEFAULT_WARNING_DAYS,
    MAX_HISTORY_COUNT,
    PARAM_EXPIRY_DAYS,
    PARAM_EXPIRY_ENABLED,
    PARAM_EXPIRY_START,
    PARAM_HISTORY_COUNT,
    PARAM_HISTORY_ENABLED,
    PARAM_REMINDER_EMAIL,
    PARAM_WARNING_DAYS,
    _to_bool,
    parse_warning_days,
)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Complexity rules
    password_complexity_enabled = fields.Boolean(
        string="Password Complexity",
        config_parameter=PARAM_COMPLEXITY_ENABLED,
        default=False,
        groups='base.group_system',
        help="Check every new password against the rules below.")
    password_min_length = fields.Integer(
        string="Minimum Password Length",
        config_parameter=PARAM_MIN_LENGTH,
        default=DEFAULT_MIN_LENGTH,
        groups='base.group_system',
        help="Minimum number of characters a password must contain (at least 1).")
    password_require_uppercase = fields.Boolean(
        string="Require Uppercase",
        config_parameter=PARAM_REQUIRE_UPPERCASE,
        default=True,
        groups='base.group_system',
        help="At least one uppercase letter (A-Z).")
    password_require_lowercase = fields.Boolean(
        string="Require Lowercase",
        config_parameter=PARAM_REQUIRE_LOWERCASE,
        default=True,
        groups='base.group_system',
        help="At least one lowercase letter (a-z).")
    password_require_number = fields.Boolean(
        string="Require Number",
        config_parameter=PARAM_REQUIRE_NUMBER,
        default=True,
        groups='base.group_system',
        help="At least one digit (0-9).")
    password_require_special = fields.Boolean(
        string="Require Special Character",
        config_parameter=PARAM_REQUIRE_SPECIAL,
        default=True,
        groups='base.group_system',
        help="At least one ASCII punctuation character, such as @ # $ % & * ! _ - + = ?. "
             "Spaces do not count.")

    # Expiry and history

    password_expiry_enabled = fields.Boolean(
        string="Password Expiry",
        config_parameter=PARAM_EXPIRY_ENABLED,
        default=False,
        groups='base.group_system',
        help="Passwords expire after the number of days below and must then be changed.")
    password_expiry_days = fields.Integer(
        string="Password Validity",
        config_parameter=PARAM_EXPIRY_DAYS,
        default=DEFAULT_EXPIRY_DAYS,
        groups='base.group_system',
        help="Number of days a password stays valid.")
    password_expiry_warning_days = fields.Char(
        string="Warn Before Expiry",
        config_parameter=PARAM_WARNING_DAYS,
        default=DEFAULT_WARNING_DAYS,
        groups='base.group_system',
        help="Days before expiry when users are warned, separated by commas "
             "(for example 7,3,1).")
    password_expiry_reminder_email = fields.Boolean(
        string="Send Reminder Emails",
        config_parameter=PARAM_REMINDER_EMAIL,
        default=True,
        groups='base.group_system',
        help="Email users on each warning day and once when the password has expired.")
    password_history_enabled = fields.Boolean(
        string="Password History",
        config_parameter=PARAM_HISTORY_ENABLED,
        default=False,
        groups='base.group_system',
        help="Users cannot reuse their recent passwords.")
    password_history_count = fields.Integer(
        string="Remembered Passwords",
        config_parameter=PARAM_HISTORY_COUNT,
        default=DEFAULT_HISTORY_COUNT,
        groups='base.group_system',
        help="Number of previous passwords that cannot be reused (1 to %s)." % MAX_HISTORY_COUNT)

    # Booleans whose default is True. For config_parameter booleans the
    # standard set_values() deletes the parameter when the value is False, and
    # the next read would then fall back to the default (True): an unticked
    # box would never stick. We store an explicit 'True'/'False' instead.
    _PASSWORD_POLICY_TRUE_DEFAULT_FIELDS = (
        'password_require_uppercase',
        'password_require_lowercase',
        'password_require_number',
        'password_require_special',
        'password_expiry_reminder_email',
    )

    @api.constrains('password_min_length')
    def _check_password_min_length(self):
        for settings in self:
            if settings.password_min_length < 1:
                raise ValidationError(self.env._("The minimum password length must be at least 1."))

    @api.constrains('password_expiry_days', 'password_expiry_warning_days',
                    'password_history_count')
    def _check_password_policy_settings(self):
        _ = self.env._
        for settings in self:
            if settings.password_expiry_days < 1:
                raise ValidationError(_("The password validity must be at least 1 day."))
            if not 1 <= settings.password_history_count <= MAX_HISTORY_COUNT:
                raise ValidationError(_("The number of remembered passwords must be between 1 and %(max)s.",
                                        max=MAX_HISTORY_COUNT))
            try:
                warning_days = parse_warning_days(settings.password_expiry_warning_days)
            except ValueError:
                raise ValidationError(_(
                    "\"Warn Before Expiry\" must contain whole numbers of days separated "
                    "by commas, for example 7,3,1."))
            if not warning_days:
                raise ValidationError(_("Enter at least one day in \"Warn Before Expiry\", for example 7,3,1."))
            if warning_days and warning_days[0] >= settings.password_expiry_days:
                raise ValidationError(_(
                    "Warning days must be smaller than the password validity (%(days)s days).",
                    days=settings.password_expiry_days))

    def set_values(self):
        icp = self.env['ir.config_parameter'].sudo()
        # Enabling expiry starts a new expiry period for every user: nobody's
        # password expires at the moment the policy is switched on.
        if self.password_expiry_enabled and not _to_bool(icp.get_param(PARAM_EXPIRY_ENABLED, False)):
            icp.set_param(PARAM_EXPIRY_START, fields.Datetime.to_string(fields.Datetime.now()))
        # Normalise "7, 3,1" to "7,3,1".
        if self.password_expiry_warning_days:
            self.password_expiry_warning_days = ','.join(
                str(days) for days in parse_warning_days(self.password_expiry_warning_days))
        # True-by-default booleans: store an explicit 'True'/'False' first;
        # super() then finds the parameter unchanged and leaves it alone.
        for name in self._PASSWORD_POLICY_TRUE_DEFAULT_FIELDS:
            icp.set_param(self._fields[name].config_parameter, str(bool(self[name])))
        return super().set_values()
