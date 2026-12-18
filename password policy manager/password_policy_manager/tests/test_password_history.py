# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import PasswordPolicyMixin

REUSE_MESSAGE = "This password was used recently"


@tagged('post_install', '-at_install')
class TestPasswordHistory(PasswordPolicyMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.set_policy(history=True, count=3)
        cls.user = new_test_user(cls.env, login='ppm_hist', password='Pass@0000', groups='base.group_user')
        cls.History = cls.env['password.policy.history'].sudo()

    def change(self, old, new):
        self.user.with_user(self.user).change_password(old, new)

    def history(self):
        return self.History.search([('user_id', '=', self.user.id)])

    def test_reuse_refused(self):
        self.change('Pass@0000', 'Pass@1111')
        with self.assertRaisesRegex(ValidationError, REUSE_MESSAGE):
            self.change('Pass@1111', 'Pass@0000')   # previous password
        with self.assertRaisesRegex(ValidationError, REUSE_MESSAGE):
            self.change('Pass@1111', 'Pass@1111')   # current password

    def test_only_last_n_remembered(self):
        for old, new in [('Pass@0000', 'Pass@1111'), ('Pass@1111', 'Pass@2222'), ('Pass@2222', 'Pass@3333')]:
            self.change(old, new)
        self.assertEqual(len(self.history()), 3)
        with self.assertRaisesRegex(ValidationError, REUSE_MESSAGE):
            self.change('Pass@3333', 'Pass@1111')
        # the 4th password back is forgotten
        self.change('Pass@3333', 'Pass@0000')
        self.assertEqual(len(self.history()), 3)

    def test_administrator_cannot_reuse_either(self):
        self.change('Pass@0000', 'Pass@1111')
        with self.assertRaisesRegex(ValidationError, REUSE_MESSAGE):
            self.user.with_user(self.admin).write({'password': 'Pass@0000'})

    def test_only_hashes_stored(self):
        self.change('Pass@0000', 'Pass@1111')
        hashes = self.history().mapped('password_hash')
        self.assertTrue(hashes)
        for hashed in hashes:
            self.assertNotIn('Pass@', hashed)
            self.assertTrue(hashed.startswith('$pbkdf2'))

    def test_disabled_allows_reuse_and_forgets(self):
        self.change('Pass@0000', 'Pass@1111')
        self.set_policy(history=False)
        self.change('Pass@1111', 'Pass@0000')
        self.assertFalse(self.history())

    def test_password_set_before_history_enabled(self):
        """A password set while the history was off is still remembered once
        the user changes it (the user is created before the feature is on)."""
        self.set_policy(history=False)
        user = new_test_user(self.env, login='ppm_hist_old', password='Old@0000', groups='base.group_user')
        self.set_policy(history=True, count=3)
        user.with_user(user).change_password('Old@0000', 'New@1111')
        self.assertEqual(len(self.History.search([('user_id', '=', user.id)])), 2)
        with self.assertRaisesRegex(ValidationError, REUSE_MESSAGE):
            user.with_user(user).change_password('New@1111', 'Old@0000')

    def test_history_not_readable_by_users(self):
        self.assertFalse(self.env['password.policy.history'].with_user(self.user).has_access('read'))
