# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.auth_signup.models.res_partner import SignupError

from ..models.password_complexity import (
    PARAM_COMPLEXITY_ENABLED,
    PARAM_MIN_LENGTH,
    PARAM_REQUIRE_LOWERCASE,
    PARAM_REQUIRE_NUMBER,
    PARAM_REQUIRE_SPECIAL,
    PARAM_REQUIRE_UPPERCASE,
)

POLICY_HEADER = "Password does not meet the configured security policy."
MSG_LENGTH = "Minimum password length must be"
MSG_UPPER = "uppercase letter"
MSG_LOWER = "lowercase letter"
MSG_NUMBER = "number"
MSG_SPECIAL = "special character"

VALID = 'Ashish@123'
INVALID = 'ashish123'  # no uppercase, no special character


class PasswordComplexityCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Users = cls.env['res.users']
        cls.icp = cls.env['ir.config_parameter'].sudo()
        cls.admin = cls.env.ref('base.user_admin')
        # Start from a known state whatever the database has configured.
        cls.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        # created before the policy is enabled, with a weak password
        cls.user = new_test_user(cls.env, login='pcm_user', password='weakpass1', groups='base.group_user')
        cls.other_user = new_test_user(cls.env, login='pcm_other', password='weakpass2', groups='base.group_user')

    def set_policy(self, enabled=True, min_length=8, upper=True, lower=True, number=True, special=True):
        """Save the policy through the real Settings form (set_values)."""
        self.env['res.config.settings'].create({
            'password_complexity_enabled': enabled,
            'password_min_length': min_length,
            'password_require_uppercase': upper,
            'password_require_lowercase': lower,
            'password_require_number': number,
            'password_require_special': special,
        }).execute()

    def errors(self, password):
        return self.Users._get_password_complexity_errors(password)

    def assertValid(self, password):
        self.assertEqual(self.errors(password), [], "%r should be accepted" % password)

    def assertInvalid(self, password, *expected):
        errors = self.errors(password)
        self.assertTrue(errors, "%r should be rejected" % password)
        for fragment in expected:
            self.assertTrue(any(fragment in e for e in errors),
                            "%r: expected an error about %r, got %s" % (password, fragment, errors))
        return errors

    def assertCanLogin(self, user, password):
        auth_info = self.Users.authenticate(
            {'login': user.login, 'password': password, 'type': 'password'},
            {'interactive': False},
        )
        self.assertEqual(auth_info['uid'], user.id)

    def assertCannotLogin(self, user, password):
        with self.assertRaises(AccessDenied):
            self.Users.authenticate(
                {'login': user.login, 'password': password, 'type': 'password'},
                {'interactive': False},
            )


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestPasswordComplexityConfig(PasswordComplexityCase):

    def test_default_configuration(self):
        for param in (PARAM_COMPLEXITY_ENABLED, PARAM_MIN_LENGTH, PARAM_REQUIRE_UPPERCASE,
                      PARAM_REQUIRE_LOWERCASE, PARAM_REQUIRE_NUMBER, PARAM_REQUIRE_SPECIAL):
            self.icp.set_param(param, False)  # remove
        self.assertEqual(self.Users._get_password_complexity_policy(), {
            'enabled': False,
            'min_length': 8,
            'require_uppercase': True,
            'require_lowercase': True,
            'require_number': True,
            'require_special': True,
        })
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.password_complexity_enabled)
        self.assertEqual(settings.password_min_length, 8)
        self.assertTrue(settings.password_require_uppercase)
        self.assertTrue(settings.password_require_lowercase)
        self.assertTrue(settings.password_require_number)
        self.assertTrue(settings.password_require_special)

    def test_configuration_persistence(self):
        self.set_policy(enabled=True, min_length=12, upper=False, lower=True, number=False, special=True)
        self.assertEqual(self.icp.get_param(PARAM_COMPLEXITY_ENABLED), 'True')
        self.assertEqual(self.icp.get_param(PARAM_MIN_LENGTH), '12')
        self.assertEqual(self.icp.get_param(PARAM_REQUIRE_UPPERCASE), 'False')
        self.assertEqual(self.icp.get_param(PARAM_REQUIRE_NUMBER), 'False')

        # a fresh settings form (new session) shows the saved values
        settings = self.env['res.config.settings'].create({})
        self.assertTrue(settings.password_complexity_enabled)
        self.assertEqual(settings.password_min_length, 12)
        self.assertFalse(settings.password_require_uppercase)
        self.assertTrue(settings.password_require_lowercase)
        self.assertFalse(settings.password_require_number)
        self.assertTrue(settings.password_require_special)

        # re-ticking works too
        self.set_policy(enabled=False, upper=True, number=True)
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.password_complexity_enabled)
        self.assertTrue(settings.password_require_uppercase)
        self.assertTrue(settings.password_require_number)

    def test_policy_enabled_and_disabled(self):
        self.set_policy(enabled=True)
        self.assertTrue(self.Users._get_password_complexity_policy()['enabled'])
        self.assertInvalid('abc')
        self.set_policy(enabled=False)
        self.assertFalse(self.Users._get_password_complexity_policy()['enabled'])
        self.assertValid('abc')

    def test_minimum_length_configuration(self):
        self.set_policy(min_length=12)
        self.assertEqual(self.Users._get_password_complexity_policy()['min_length'], 12)
        errors = self.assertInvalid('Ashish@123', MSG_LENGTH)
        self.assertIn("12 characters", errors[0])
        self.assertValid('Ashish@12345')

    def test_minimum_length_must_be_positive(self):
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'password_min_length': 0})
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'password_min_length': -3})
        # a bad value written directly in the parameter never disables the rule
        self.icp.set_param(PARAM_MIN_LENGTH, '0')
        self.assertEqual(self.Users._get_password_complexity_policy()['min_length'], 1)
        self.icp.set_param(PARAM_MIN_LENGTH, 'abc')
        self.assertEqual(self.Users._get_password_complexity_policy()['min_length'], 8)

    def test_each_requirement_toggle(self):
        cases = [
            ('upper', 'ashish@123', MSG_UPPER),
            ('lower', 'ASHISH@123', MSG_LOWER),
            ('number', 'Ashish@abc', MSG_NUMBER),
            ('special', 'Ashish1234', MSG_SPECIAL),
        ]
        for flag, password, message in cases:
            with self.subTest(requirement=flag):
                self.set_policy()
                self.assertInvalid(password, message)
                self.set_policy(**{flag: False})
                self.assertValid(password)

    def test_only_admins_can_change_settings(self):
        with self.assertRaises(AccessError):
            self.env['res.config.settings'].with_user(self.user).create({
                'password_complexity_enabled': False,
            }).execute()
        with self.assertRaises(AccessError):
            self.icp.with_user(self.user).sudo(False).set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        for name in ('password_complexity_enabled', 'password_min_length', 'password_require_uppercase',
                     'password_require_lowercase', 'password_require_number', 'password_require_special'):
            self.assertEqual(self.env['res.config.settings']._fields[name].groups, 'base.group_system')


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestPasswordComplexityRules(PasswordComplexityCase):

    def setUp(self):
        super().setUp()
        self.set_policy(enabled=True, min_length=8)

    def test_password_table(self):
        table = [
            ('Ashish@123', True),
            ('ashish@123', False),
            ('ASHISH@123', False),
            ('Ashish@abc', False),
            ('Ashish123', False),
            ('Ash@1', False),
            ('Ashish 123', False),
            ('Ashish@ 123', True),
        ]
        for password, expected in table:
            with self.subTest(password=password):
                if expected:
                    self.assertValid(password)
                else:
                    self.assertInvalid(password)

    def test_specific_failures(self):
        self.assertEqual(len(self.assertInvalid('ashish@123', MSG_UPPER)), 1)
        self.assertEqual(len(self.assertInvalid('ASHISH@123', MSG_LOWER)), 1)
        self.assertEqual(len(self.assertInvalid('Ashish@abc', MSG_NUMBER)), 1)
        self.assertEqual(len(self.assertInvalid('Ashish123', MSG_SPECIAL)), 1)
        self.assertEqual(len(self.assertInvalid('Ash@1', MSG_LENGTH)), 1)

    def test_length_boundaries(self):
        self.assertValid('Abcde@12')       # exactly 8
        self.assertInvalid('Abcd@12', MSG_LENGTH)  # 7

    def test_multiple_missing_requirements(self):
        errors = self.assertInvalid('abc', MSG_LENGTH, MSG_UPPER, MSG_NUMBER, MSG_SPECIAL)
        self.assertEqual(len(errors), 4)
        errors = self.assertInvalid('', MSG_LENGTH, MSG_UPPER, MSG_LOWER, MSG_NUMBER, MSG_SPECIAL)
        self.assertEqual(len(errors), 5)

    def test_only_enabled_rules_reported(self):
        self.set_policy(min_length=3, upper=False, lower=False, number=True, special=False)
        errors = self.errors('abc')
        self.assertEqual(len(errors), 1)
        self.assertIn(MSG_NUMBER, errors[0])

    def test_whitespace_is_not_special(self):
        for password in ('Ashish 123', 'Ashish\t123', 'Ashish\n123', 'Ashish 123'):
            with self.subTest(password=repr(password)):
                self.assertInvalid(password, MSG_SPECIAL)
        # whitespace is allowed and counts toward the length
        self.assertValid('Ab1@    ')

    def test_unicode_characters(self):
        # non-ASCII letters/digits do not satisfy the ASCII rules ...
        self.assertInvalid('ÉÀÜÖÄ@123', MSG_LOWER)
        self.assertInvalid('éàüöä@123', MSG_UPPER)
        self.assertInvalid('Ashish@٣٤٥', MSG_NUMBER)   # Arabic-Indic digits
        # ... and are never mistaken for special characters
        self.assertInvalid('Ashishé123', MSG_SPECIAL)
        self.assertInvalid('Ashish€123', MSG_SPECIAL)  # non-ASCII symbol
        # but they are allowed alongside the required characters
        self.assertValid('Ashish@123é')

    def test_error_message_hides_password(self):
        secret = 'secretpw'
        with self.assertRaises(ValidationError) as ctx:
            self.Users._check_password_complexity(secret)
        message = str(ctx.exception)
        self.assertIn(POLICY_HEADER, message)
        self.assertIn(MSG_UPPER, message)
        self.assertNotIn(secret, message)

    def test_policy_disabled(self):
        self.set_policy(enabled=False)
        for password in ('a', 'abc', 'Ashish 123', ''):
            self.assertValid(password)
        self.Users._check_password_complexity('a')  # no exception


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestPasswordComplexityIntegration(PasswordComplexityCase):

    def setUp(self):
        super().setUp()
        self.set_policy(enabled=True, min_length=8)

    def test_policy_readable_by_any_user(self):
        # used by the backend live checklist (rules only, nothing secret)
        policy = self.Users.with_user(self.user).get_password_complexity_policy()
        self.assertTrue(policy['enabled'])
        self.assertEqual(policy['min_length'], 8)

    def test_existing_password_still_works(self):
        # 'weakpass1' was set before the policy and violates it
        self.assertCanLogin(self.user, 'weakpass1')

    def test_write_password(self):
        with self.assertRaisesRegex(ValidationError, POLICY_HEADER):
            self.user.write({'password': INVALID})
        self.assertCanLogin(self.user, 'weakpass1')

        self.user.write({'password': VALID})
        self.assertCanLogin(self.user, VALID)
        self.assertCannotLogin(self.user, 'weakpass1')

    def test_sudo_does_not_bypass(self):
        with self.assertRaises(ValidationError):
            self.user.sudo().write({'password': INVALID})
        with self.assertRaises(ValidationError):
            self.user.with_context(password_complexity_skip=True).sudo().write({'password': INVALID})

    def test_admin_sets_other_user_password(self):
        user_as_admin = self.user.with_user(self.admin)
        with self.assertRaises(ValidationError):
            user_as_admin.write({'password': INVALID})
        user_as_admin.write({'password': VALID})
        self.assertCanLogin(self.user, VALID)

    def test_new_password_field_is_no_bypass(self):
        # In standard Odoo 19 the legacy res.users.new_password field does not
        # store anything (its inverse assigns the protected `password` field).
        # Whatever Odoo does with it, a weak value must never become usable.
        try:
            self.user.with_user(self.admin).write({'new_password': INVALID})
        except ValidationError:
            pass
        self.assertCannotLogin(self.user, INVALID)
        self.assertCanLogin(self.user, 'weakpass1')

        try:
            user = self.Users.with_user(self.admin).create(
                {'name': 'Weak', 'login': 'pcm_weak2', 'new_password': INVALID})
        except ValidationError:
            pass
        else:
            self.assertCannotLogin(user, INVALID)

    def test_admin_change_password_wizard(self):
        def run_wizard(password):
            wizard = self.env['change.password.wizard'].with_user(self.admin).create({
                'user_ids': [Command.create({
                    'user_id': self.user.id,
                    'user_login': self.user.login,
                    'new_passwd': password,
                })],
            })
            wizard.change_password_button()

        with self.assertRaises(ValidationError):
            run_wizard(INVALID)
        self.assertCanLogin(self.user, 'weakpass1')
        run_wizard(VALID)
        self.assertCanLogin(self.user, VALID)

    def test_user_changes_own_password(self):
        Users = self.Users.with_user(self.user)
        with self.assertRaises(ValidationError):
            Users.change_password('weakpass1', INVALID)
        self.assertCanLogin(self.user, 'weakpass1')

        Users.change_password('weakpass1', VALID)
        self.assertCanLogin(self.user, VALID)

    def test_wrong_old_password_checked_first(self):
        with self.assertRaises(AccessDenied):
            self.Users.with_user(self.user).change_password('wrong-old', VALID)

    def test_change_password_strips_spaces(self):
        # standard _change_password strips surrounding spaces before setting
        self.user._change_password('  %s  ' % VALID)
        self.assertCanLogin(self.user, VALID)
        with self.assertRaises(ValidationError):
            self.user._change_password('  Ashish123  ')

    def test_empty_password_still_refused_by_odoo(self):
        with self.assertRaises(UserError):
            self.user._change_password('   ')

    def test_create_user_with_password(self):
        with self.assertRaises(ValidationError):
            self.Users.create({'name': 'Weak', 'login': 'pcm_weak', 'password': INVALID})
        self.assertFalse(self.Users.search([('login', '=', 'pcm_weak')]))

        user = self.Users.create({'name': 'Strong', 'login': 'pcm_strong', 'password': VALID})
        self.assertCanLogin(user, VALID)

    def test_create_user_without_password(self):
        user = self.Users.create({'name': 'No Password', 'login': 'pcm_nopw'})
        self.assertTrue(user)

    def test_multi_user_write(self):
        other = self.other_user
        users = self.user | other
        with self.assertRaises(ValidationError):
            users.write({'password': INVALID})
        self.assertCanLogin(other, 'weakpass2')
        users.write({'password': VALID})
        self.assertCanLogin(self.user, VALID)
        self.assertCanLogin(other, VALID)

    def test_hash_stored_not_plaintext(self):
        self.user.write({'password': VALID})
        self.env.flush_all()
        self.env.cr.execute("SELECT password FROM res_users WHERE id = %s", [self.user.id])
        [stored] = self.env.cr.fetchone()
        self.assertNotEqual(stored, VALID)
        self.assertTrue(stored.startswith('$pbkdf2-sha512$'))

    def test_policy_disabled_allows_weak_passwords(self):
        self.set_policy(enabled=False)
        self.user.write({'password': 'x'})
        self.assertCanLogin(self.user, 'x')
        self.Users.with_user(self.user).change_password('x', 'y')
        self.assertCanLogin(self.user, 'y')

    def test_legacy_plaintext_rehash_on_init(self):
        # Odoo hashes plaintext passwords written with SQL in res.users.init();
        # that must keep working (module updates) even if they violate the policy.
        self.env.flush_all()
        self.env.cr.execute("UPDATE res_users SET password = %s WHERE id = %s", ['legacy', self.user.id])
        self.Users.init()
        self.env.cr.execute("SELECT password FROM res_users WHERE id = %s", [self.user.id])
        [stored] = self.env.cr.fetchone()
        self.assertTrue(stored.startswith('$pbkdf2-sha512$'))
        self.assertCanLogin(self.user, 'legacy')
        # and the exemption does not leak to later operations
        with self.assertRaises(ValidationError):
            self.user.write({'password': INVALID})


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestPasswordComplexitySignup(PasswordComplexityCase):

    def setUp(self):
        super().setUp()
        self.set_policy(enabled=True, min_length=8)

    def test_public_signup(self):
        self.icp.set_param('auth_signup.invitation_scope', 'b2c')
        Users = self.Users.sudo()
        with self.assertRaisesRegex(SignupError, POLICY_HEADER):
            Users.signup({'login': 'pcm_signup_weak@example.com', 'name': 'Weak', 'password': INVALID})
        self.assertFalse(Users.search([('login', '=', 'pcm_signup_weak@example.com')]))

        login, password = Users.signup({'login': 'pcm_signup@example.com', 'name': 'Strong', 'password': VALID})
        user = Users.search([('login', '=', login)])
        self.assertTrue(user)
        self.assertCanLogin(user, password)

    def test_reset_password_with_token(self):
        partner = self.user.partner_id.sudo()
        Users = self.Users.sudo()

        def new_token():
            partner.signup_prepare(signup_type='reset')
            return partner._generate_signup_token()

        with self.assertRaisesRegex(ValidationError, POLICY_HEADER):
            Users.signup({'password': INVALID}, new_token())
        self.assertCanLogin(self.user, 'weakpass1')

        Users.signup({'password': VALID}, new_token())
        self.assertCanLogin(self.user, VALID)

