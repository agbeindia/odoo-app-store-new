# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from datetime import timedelta

from odoo import fields

from ..models.res_users import PARAM_EXPIRY_START


class PasswordPolicyMixin:
    """Helpers shared by the test classes."""

    @classmethod
    def set_policy(cls, expiry=False, days=30, warning='7,3,1', email=True, history=False, count=5):
        """Save the policy through the real Settings form (set_values)."""
        cls.env['res.config.settings'].create({
            'password_expiry_enabled': expiry,
            'password_expiry_days': days,
            'password_expiry_warning_days': warning,
            'password_expiry_reminder_email': email,
            'password_history_enabled': history,
            'password_history_count': count,
        }).execute()

    @classmethod
    def set_expiry_start(cls, days_ago):
        cls.env['ir.config_parameter'].sudo().set_param(
            PARAM_EXPIRY_START,
            fields.Datetime.to_string(fields.Datetime.now() - timedelta(days=days_ago)))

    @classmethod
    def set_password_age(cls, user, days_ago):
        """Pretend the password of ``user`` was set ``days_ago`` days ago
        (and expiry enabled long before)."""
        cls.set_expiry_start(1000)
        user.sudo().password_last_change = fields.Datetime.now() - timedelta(days=days_ago, minutes=1)

    def status(self, user):
        return self.env['res.users'].sudo()._password_policy_status(user.id)[0]
