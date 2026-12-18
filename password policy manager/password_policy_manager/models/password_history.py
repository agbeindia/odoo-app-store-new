# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import fields, models


class PasswordPolicyHistory(models.Model):
    """Hashes of previous passwords, used to refuse password reuse.

    Only hashes are stored (the same hash Odoo keeps in res_users.password),
    never a plaintext password. Kept to the configured history size and
    deleted when the history feature is off.
    """
    _name = 'password.policy.history'
    _description = 'Password History'
    _order = 'id desc'

    user_id = fields.Many2one('res.users', string="User", required=True, index=True, ondelete='cascade')
    password_hash = fields.Char(string="Password Hash", required=True, groups='base.group_system')
