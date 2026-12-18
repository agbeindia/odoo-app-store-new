# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo.exceptions import AccessDenied, AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.res_users import PARAM_REMINDER_EMAIL
from .common import PasswordPolicyMixin

PASSWORD = 'Initial@123'


@tagged('post_install', '-at_install')
class TestPasswordExpiry(PasswordPolicyMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.set_policy(expiry=False)
        cls.user = new_test_user(cls.env, login='ppm_user', password=PASSWORD,
                                 email='ppm_user@example.com', groups='base.group_user')
        cls.portal = new_test_user(cls.env, login='ppm_portal', password=PASSWORD,
                                   email='ppm_portal@example.com', groups='base.group_portal')
        cls.Users = cls.env['res.users'].with_user(cls.admin)

    def change_own_password(self, user, old, new):
        user.with_user(user).change_password(old, new)

    def mails_for(self, user):
        return self.env['mail.mail'].sudo().search([
            ('model', '=', 'res.users'), ('res_id', '=', user.id)])

    # ------------------------------------------------------------------
    def test_expiry_disabled_by_default(self):
        self.set_password_age(self.user, 400)
        self.assertIsNone(self.status(self.user))
        self.assertEqual(self.user.with_user(self.admin).password_policy_state, 'ok')

    def test_enabling_expiry_starts_new_period(self):
        """Old passwords do not expire at the moment expiry is switched on."""
        self.set_password_age(self.user, 400)
        self.set_policy(expiry=True, days=30)
        self.assertIsNone(self.status(self.user))
        self.assertEqual(self.user.with_user(self.admin).password_days_left, 30)

    def test_expired_and_expiring(self):
        self.set_policy(expiry=True, days=30, warning='7,3,1')
        user = self.user.with_user(self.admin)

        self.set_password_age(self.user, 10)
        self.assertIsNone(self.status(self.user))
        self.assertEqual(user.password_policy_state, 'ok')

        self.set_password_age(self.user, 25)
        status, days_left = self.env['res.users']._password_policy_status(self.user.id)
        self.assertEqual((status, days_left), ('warning', 5))
        self.assertEqual(user.password_policy_state, 'expiring')
        self.assertIn(self.user, self.Users.search([('password_policy_state', '=', 'expiring')]))

        self.set_password_age(self.user, 31)
        self.assertEqual(self.status(self.user), 'expired')
        self.user.invalidate_recordset()
        self.assertEqual(user.password_policy_state, 'expired')
        self.assertIn(self.user, self.Users.search([('password_policy_state', '=', 'expired')]))
        self.assertNotIn(self.user, self.Users.search([('password_policy_state', 'in', ['ok', 'expiring'])]))
        self.assertIn(self.user, self.Users.search([('password_policy_state', '!=', 'ok')]))

    def test_portal_users_are_in_scope(self):
        self.set_policy(expiry=True, days=30)
        self.set_password_age(self.portal, 31)
        self.assertEqual(self.status(self.portal), 'expired')
        self.assertEqual(self.portal.with_user(self.admin).password_user_type, 'portal')

    def test_status_in_form_onchange(self):
        """The user form computes the status on NewId records (onchange): no SQL error,
        the saved user keeps its status, an unsaved user is not applicable."""
        self.set_policy(expiry=True, days=30)
        Users = self.env['res.users'].with_user(self.admin)
        edited = Users.new({'name': 'Edited'}, origin=Users.browse(self.user.id))
        self.assertEqual(edited.password_policy_state, 'ok')
        self.assertTrue(edited.password_is_set)
        self.assertEqual(Users.new({'name': 'Unsaved'}).password_policy_state, 'not_applicable')
        # the real onchange of the user form, as when access rights are changed
        Users.browse(self.user.id).onchange(
            {'name': 'Edited'}, ['name'], {'name': {}, 'password_policy_state': {}, 'password_days_left': {}})

    def test_user_without_password_not_applicable(self):
        self.set_policy(expiry=True, days=30)
        invited = self.env['res.users'].create({'name': 'Invited', 'login': 'ppm_invited',
                                                'group_ids': [(6, 0, self.env.ref('base.group_portal').ids)]})
        self.assertIsNone(self.status(invited))
        self.assertEqual(invited.with_user(self.admin).password_policy_state, 'not_applicable')
        self.assertIn(invited, self.Users.search([('password_policy_state', '=', 'not_applicable')]))
        self.assertNotIn(invited, self.Users.search([('password_is_set', '=', True)]))

    def test_password_change_restarts_period(self):
        self.set_policy(expiry=True, days=30)
        self.set_password_age(self.user, 31)
        self.assertEqual(self.status(self.user), 'expired')
        self.change_own_password(self.user, PASSWORD, 'Brand@New456')
        self.assertIsNone(self.status(self.user))
        self.assertEqual(self.user.with_user(self.admin).password_days_left, 30)

    # ------------------------------------------------------------------
    def test_force_reset(self):
        self.Users.browse(self.user.id).action_force_password_reset()
        user = self.user.with_user(self.admin)
        self.assertTrue(user.password_reset_required)
        self.assertEqual(user.password_reset_requested_by_id, self.admin)
        self.assertTrue(user.password_reset_requested_date)
        self.assertEqual(self.status(self.user), 'reset')
        self.assertEqual(user.password_policy_state, 'reset')

        # a password set by the administrator keeps the required change
        self.user.with_user(self.admin).write({'password': 'Temporary@789'})
        self.assertEqual(self.status(self.user), 'reset')

        # the user's own change ends it
        self.change_own_password(self.user, 'Temporary@789', 'Mine@2026x')
        self.user.invalidate_recordset()
        self.assertFalse(user.password_reset_required)
        self.assertFalse(user.password_reset_requested_by_id)
        self.assertIsNone(self.status(self.user))

    def test_force_reset_cancel_and_scope(self):
        no_password = self.env['res.users'].create({'name': 'No Password', 'login': 'ppm_nopwd'})
        superuser = self.env.ref('base.user_root')
        result = self.Users.browse([self.user.id, self.portal.id, no_password.id, superuser.id]) \
            .with_context(active_test=False).action_force_password_reset()
        self.assertEqual(result['params']['type'], 'success')
        self.assertIn('2 user(s) skipped', result['params']['message'])
        self.assertEqual(self.status(self.user), 'reset')
        self.assertEqual(self.status(self.portal), 'reset')
        self.assertFalse(no_password.with_user(self.admin).password_reset_required)

        self.Users.browse([self.user.id, self.portal.id]).action_cancel_password_reset()
        self.assertIsNone(self.status(self.user))
        self.assertIsNone(self.status(self.portal))

    def test_force_reset_skips_own_account(self):
        result = self.Users.browse([self.user.id, self.admin.id]).action_force_password_reset()
        self.assertEqual(result['params']['type'], 'success')
        self.assertIn('Your own account was skipped', result['params']['message'])
        self.assertEqual(self.status(self.user), 'reset')
        self.assertIsNone(self.status(self.admin))

        result = self.Users.browse(self.admin.id).action_force_password_reset()
        self.assertEqual(result['params']['type'], 'warning')
        self.assertIsNone(self.status(self.admin))

    def test_force_reset_requires_user_admin(self):
        other = new_test_user(self.env, login='ppm_other', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.user.with_user(other).action_force_password_reset()
        with self.assertRaises(AccessError):
            self.env['res.users'].with_user(other).get_password_policy_dashboard()

    # ------------------------------------------------------------------
    def test_rpc_login_refused_when_expired(self):
        self.set_policy(expiry=True, days=30)
        self.set_password_age(self.user, 31)
        credential = {'login': self.user.login, 'password': PASSWORD, 'type': 'password'}
        user_env = self.user.with_user(self.user)
        with self.assertRaises(AccessDenied):
            user_env._check_credentials(credential, {'interactive': False})
        # the browser login still works, so the user reaches the change page
        info = user_env._check_credentials(credential, {'interactive': True})
        self.assertEqual(info['uid'], self.user.id)

    # ------------------------------------------------------------------
    def test_reminder_emails(self):
        self.set_policy(expiry=True, days=30, warning='7,3,1', email=True)
        Users = self.env['res.users']

        self.set_password_age(self.user, 20)  # 10 days left: nothing yet
        Users._cron_password_expiry_reminders()
        self.assertFalse(self.mails_for(self.user))

        self.set_password_age(self.user, 25)  # 5 days left: 7-day reminder
        Users._cron_password_expiry_reminders()
        mails = self.mails_for(self.user)
        self.assertEqual(len(mails), 1)
        self.assertIn('expires in 5 day(s)', mails.subject)
        self.assertIn(self.user.partner_id, mails.recipient_ids)
        self.assertEqual(self.user.sudo().password_reminder_sent, '7')

        Users._cron_password_expiry_reminders()  # same step: no new email
        self.assertEqual(len(self.mails_for(self.user)), 1)

        self.set_password_age(self.user, 29)  # 1 day left
        Users._cron_password_expiry_reminders()
        self.assertEqual(len(self.mails_for(self.user)), 2)
        self.assertEqual(self.user.sudo().password_reminder_sent, '1')

        self.set_password_age(self.user, 31)  # expired notice, once
        Users._cron_password_expiry_reminders()
        Users._cron_password_expiry_reminders()
        mails = self.mails_for(self.user)
        self.assertEqual(len(mails), 3)
        self.assertIn('has expired', mails.sorted('id')[-1].subject)

        # a new password starts again from scratch
        self.change_own_password(self.user, PASSWORD, 'Brand@New456')
        self.assertFalse(self.user.sudo().password_reminder_sent)

    def test_reminder_emails_disabled(self):
        self.set_policy(expiry=True, days=30, email=False)
        self.set_password_age(self.user, 29)
        self.env['res.users']._cron_password_expiry_reminders()
        self.assertFalse(self.mails_for(self.user))

    # ------------------------------------------------------------------
    def test_dashboard(self):
        self.set_policy(expiry=True, days=30)
        self.set_password_age(self.user, 31)
        self.set_password_age(self.portal, 25)
        data = self.env['res.users'].with_user(self.admin).get_password_policy_dashboard()
        Users = self.Users
        self.assertEqual(data['expired'], Users.search_count([('password_policy_state', '=', 'expired')]))
        self.assertEqual(data['expiring'], Users.search_count([('password_policy_state', '=', 'expiring')]))
        self.assertGreaterEqual(data['expired'], 1)
        self.assertGreaterEqual(data['expiring'], 1)
        self.assertEqual(data['total'], Users.search_count([('password_policy_state', '!=', 'not_applicable')]))
        self.assertEqual(data['total'], data['internal'] + data['portal'])
        self.assertEqual(data['compliant'],
                         Users.search_count([('password_policy_state', 'in', ['ok', 'expiring'])]))
        self.assertEqual(data['compliance'], round(data['compliant'] * 100 / data['total']))

    # ------------------------------------------------------------------
    def test_settings_validation(self):
        with self.assertRaises(ValidationError):
            self.set_policy(expiry=True, days=5, warning='7,3,1')
        with self.assertRaises(ValidationError):
            self.set_policy(expiry=True, days=30, warning='seven')
        with self.assertRaises(ValidationError):
            self.set_policy(expiry=True, days=30, warning='')
        with self.assertRaises(ValidationError):
            self.set_policy(history=True, count=0)
        with self.assertRaises(ValidationError):
            self.set_policy(history=True, count=25)

    def test_settings_values_stick(self):
        self.set_policy(expiry=True, days=60, warning=' 3, 10 ,1', email=False, history=True, count=8)
        icp = self.env['ir.config_parameter'].sudo()
        self.assertEqual(icp.get_param(PARAM_REMINDER_EMAIL), 'False')
        policy = self.env['res.users']._get_password_policy()
        self.assertEqual(policy['expiry_days'], 60)
        self.assertEqual(policy['warning_days'], [10, 3, 1])
        self.assertFalse(policy['reminder_email'])
        self.assertTrue(policy['history_enabled'])
        self.assertEqual(policy['history_count'], 8)
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.password_expiry_reminder_email)
        self.assertEqual(settings.password_expiry_warning_days, '10,3,1')
