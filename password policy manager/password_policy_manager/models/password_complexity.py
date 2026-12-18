# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Password complexity rules: minimum length and character classes.

The check itself runs in ``res.users._set_password`` (models/res_users.py),
before the password history check, for every new plaintext password.
"""
import string

from odoo import api, models
from odoo.exceptions import ValidationError
from odoo.tools import str2bool

PARAM_COMPLEXITY_ENABLED = 'password_policy_manager.complexity_enabled'
PARAM_MIN_LENGTH = 'password_policy_manager.complexity_min_length'
PARAM_REQUIRE_UPPERCASE = 'password_policy_manager.complexity_require_uppercase'
PARAM_REQUIRE_LOWERCASE = 'password_policy_manager.complexity_require_lowercase'
PARAM_REQUIRE_NUMBER = 'password_policy_manager.complexity_require_number'
PARAM_REQUIRE_SPECIAL = 'password_policy_manager.complexity_require_special'

DEFAULT_MIN_LENGTH = 8

# policy key -> (ir.config_parameter key, default)
BOOLEAN_COMPLEXITY_PARAMS = {
    'enabled': (PARAM_COMPLEXITY_ENABLED, False),
    'require_uppercase': (PARAM_REQUIRE_UPPERCASE, True),
    'require_lowercase': (PARAM_REQUIRE_LOWERCASE, True),
    'require_number': (PARAM_REQUIRE_NUMBER, True),
    'require_special': (PARAM_REQUIRE_SPECIAL, True),
}

# Explicit ASCII character classes. Unicode letters/digits (e.g. "É", "٣")
# and whitespace belong to none of them, so they never satisfy a rule.
UPPERCASE_CHARS = frozenset(string.ascii_uppercase)    # A-Z
LOWERCASE_CHARS = frozenset(string.ascii_lowercase)    # a-z
NUMBER_CHARS = frozenset(string.digits)                # 0-9
SPECIAL_CHARS = frozenset(string.punctuation)          # !"#$%&'()*+,-./:;<=>?@[\]^_`{|}~


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model
    def _get_password_complexity_policy(self):
        """Return the complexity rules as a dict.

        Read with sudo: the check must also work for portal users, signup
        (public user) and so on.

        :return: dict with keys ``enabled``, ``min_length``,
                 ``require_uppercase``, ``require_lowercase``,
                 ``require_number``, ``require_special``
        """
        icp = self.env['ir.config_parameter'].sudo()
        policy = {}
        for key, (param, default) in BOOLEAN_COMPLEXITY_PARAMS.items():
            value = icp.get_param(param)
            policy[key] = default if value in (None, False, '') else str2bool(value, default)
        try:
            min_length = int(icp.get_param(PARAM_MIN_LENGTH, DEFAULT_MIN_LENGTH))
        except (TypeError, ValueError):
            min_length = DEFAULT_MIN_LENGTH
        policy['min_length'] = max(1, min_length)
        return policy

    @api.model
    def get_password_complexity_policy(self):
        """Public (RPC) access to the rules, for the live password checklist.

        Returns only the rules (the same ones the signup page shows to
        anonymous visitors), so any authenticated user may read them.
        """
        return self._get_password_complexity_policy()

    @api.model
    def _get_password_complexity_errors(self, password, policy=None):
        """Return the list of rules ``password`` does not satisfy.

        An empty list means the password is acceptable (or the rules are
        disabled). Messages never contain the password itself.
        """
        if policy is None:
            policy = self._get_password_complexity_policy()
        if not policy['enabled']:
            return []

        password = password or ''
        chars = set(password)
        _ = self.env._
        errors = []
        if len(password) < policy['min_length']:
            errors.append(_("Minimum password length must be %(length)s characters.",
                            length=policy['min_length']))
        if policy['require_uppercase'] and not chars & UPPERCASE_CHARS:
            errors.append(_("At least one uppercase letter (A-Z) is required."))
        if policy['require_lowercase'] and not chars & LOWERCASE_CHARS:
            errors.append(_("At least one lowercase letter (a-z) is required."))
        if policy['require_number'] and not chars & NUMBER_CHARS:
            errors.append(_("At least one number (0-9) is required."))
        if policy['require_special'] and not chars & SPECIAL_CHARS:
            errors.append(_("At least one special character (such as @ # $ % & * ! _ - + = ?) is required."))
        return errors

    @api.model
    def _check_password_complexity(self, password):
        """Raise a ValidationError listing every rule ``password`` fails."""
        errors = self._get_password_complexity_errors(password)
        if errors:
            raise ValidationError("%s\n\n%s" % (
                self.env._("Password does not meet the configured security policy."),
                "\n".join("- %s" % error for error in errors),
            ))
