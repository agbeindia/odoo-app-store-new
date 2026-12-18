# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Forced password change and expiry warning, through real HTTP requests.

HttpCase.authenticate() logs in like a non-interactive (RPC) client, which an
expired password refuses: the tests log in first and then make the password
expire. The guard checks the password on every request anyway.
"""
from urllib.parse import parse_qs, urlparse

from odoo.tests import HttpCase, JsonRpcException, new_test_user, tagged
from odoo.tools import mute_logger

from ..models.password_complexity import PARAM_COMPLEXITY_ENABLED, PARAM_MIN_LENGTH
from .common import PasswordPolicyMixin

PASSWORD = 'Initial@123'
NEW_PASSWORD = 'Changed@456'


@tagged('post_install', '-at_install')
class TestPasswordChangeFlow(PasswordPolicyMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_policy(expiry=True, days=30, warning='7,3,1')
        cls.user = new_test_user(cls.env, login='ppm_flow', password=PASSWORD, groups='base.group_user')
        cls.portal = new_test_user(cls.env, login='ppm_flow_portal', password=PASSWORD,
                                   groups='base.group_portal')

    def get(self, url):
        return self.url_open(url, allow_redirects=False)

    def assertRedirectsToChangePage(self, response, redirect=None):
        self.assertIn(response.status_code, (302, 303))
        location = urlparse(response.headers['Location'])
        self.assertEqual(location.path, '/web/password/change')
        if redirect is not None:
            self.assertEqual(parse_qs(location.query).get('redirect'), [redirect])

    def submit(self, old, new, confirm=None, redirect='/odoo'):
        page = self.url_open('/web/password/change?redirect=' + redirect)
        self.assertEqual(page.status_code, 200)
        return self.url_open('/web/password/change', data={
            'csrf_token': self.csrf_token(page.text),
            'redirect': redirect,
            'old_password': old,
            'new_password': new,
            'confirm_password': confirm if confirm is not None else new,
        }, allow_redirects=False)

    @staticmethod
    def csrf_token(html):
        marker = 'name="csrf_token" value="'
        start = html.index(marker) + len(marker)
        return html[start:html.index('"', start)]

    # ------------------------------------------------------------------
    def test_expired_password_blocks_everything(self):
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 31)

        self.assertRedirectsToChangePage(self.get('/odoo'), '/odoo')
        self.assertRedirectsToChangePage(self.get('/odoo/action-base.action_res_users'))
        with self.assertRaises(JsonRpcException) as error:
            self.make_jsonrpc_request('/web/session/get_session_info')
        self.assertEqual(error.exception.args[0], 'odoo.http.SessionExpiredException')

        page = self.url_open('/web/password/change?redirect=/odoo')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Your password has expired', page.text)
        self.assertNotIn('Remind me later', page.text)
        # the change page cannot be skipped
        self.assertRedirectsToChangePage(self.get('/web/password/skip?redirect=/odoo'))

    def test_change_password_unblocks(self):
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 31)

        response = self.submit('wrong-password', NEW_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn('The current password you entered is incorrect.', response.text)

        response = self.submit(PASSWORD, NEW_PASSWORD, confirm='Different@1')
        self.assertIn('must be identical', response.text)

        response = self.submit(PASSWORD, NEW_PASSWORD)
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(urlparse(response.headers['Location']).path, '/odoo')
        # still logged in (session token refreshed) and no longer redirected
        self.assertEqual(self.get('/odoo').status_code, 200)
        self.assertEqual(self.make_jsonrpc_request('/web/session/get_session_info')['uid'], self.user.id)

    def test_redirect_stays_local(self):
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 31)
        response = self.submit(PASSWORD, NEW_PASSWORD, redirect='//evil.example.com')
        location = urlparse(response.headers['Location'])
        self.assertNotIn('evil', location.netloc)
        self.assertEqual(location.path, '/odoo')

    def test_force_reset_applies_to_open_session(self):
        self.authenticate(self.user.login, PASSWORD)
        self.assertEqual(self.get('/odoo').status_code, 200)
        self.user.with_user(self.env.ref('base.user_admin')).action_force_password_reset()
        response = self.get('/odoo')
        self.assertRedirectsToChangePage(response)
        page = self.url_open(response.headers['Location'])
        self.assertIn('Your administrator requires you to change your password', page.text)
        self.submit(PASSWORD, NEW_PASSWORD)
        self.assertEqual(self.get('/odoo').status_code, 200)

    def test_expiry_warning_once_per_session(self):
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 25)  # 5 days left
        response = self.get('/odoo')
        self.assertRedirectsToChangePage(response, '/odoo')
        page = self.url_open(response.headers['Location'])
        self.assertIn('Your password expires in', page.text)
        self.assertIn('Remind me later', page.text)
        # RPC calls are not interrupted by a warning
        self.make_jsonrpc_request('/web/session/get_session_info')

        response = self.get('/web/password/skip?redirect=/odoo')
        self.assertEqual(urlparse(response.headers['Location']).path, '/odoo')
        self.assertEqual(self.get('/odoo').status_code, 200)

    def test_complexity_on_change_page(self):
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_COMPLEXITY_ENABLED, 'True')
        icp.set_param(PARAM_MIN_LENGTH, '10')
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 31)

        page = self.url_open('/web/password/change?redirect=/odoo')
        self.assertIn('name="password_complexity_checklist"', page.text)
        response = self.submit(PASSWORD, 'weak')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Password does not meet the configured security policy.', response.text)
        self.assertIn('Minimum password length must be 10 characters.', response.text)
        self.assertEqual(self.status(self.user), 'expired')

        response = self.submit(PASSWORD, 'Strong@Pass2026')
        self.assertIn(response.status_code, (302, 303))
        self.assertIsNone(self.status(self.user))

        icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        self.set_password_age(self.user, 31)
        page = self.url_open('/web/password/change?redirect=/odoo')
        self.assertNotIn('password_complexity_checklist', page.text)

    def test_portal_user(self):
        self.authenticate(self.portal.login, PASSWORD)
        self.set_password_age(self.portal, 31)
        self.assertRedirectsToChangePage(self.get('/web/login_successful'))
        response = self.submit(PASSWORD, NEW_PASSWORD, redirect='/web/login_successful')
        self.assertEqual(urlparse(response.headers['Location']).path, '/web/login_successful')

    def test_logout_and_assets_allowed(self):
        self.authenticate(self.user.login, PASSWORD)
        self.set_password_age(self.user, 31)
        self.assertNotIn('/web/password/change', self.get('/web/session/logout').headers.get('Location', ''))

    def test_no_redirect_when_compliant(self):
        self.authenticate(self.user.login, PASSWORD)
        self.assertEqual(self.get('/odoo').status_code, 200)
        response = self.get('/web/password/change?redirect=/odoo')
        self.assertEqual(urlparse(response.headers['Location']).path, '/odoo')

    @mute_logger('odoo.addons.rpc.controllers.xmlrpc')  # deprecation warning of /xmlrpc
    def test_xmlrpc_refused_when_expired(self):
        common = self.xmlrpc_common
        self.assertEqual(common.authenticate(self.env.cr.dbname, self.user.login, PASSWORD, {}), self.user.id)
        self.set_password_age(self.user, 31)
        self.env.registry.clear_cache()
        self.assertFalse(common.authenticate(self.env.cr.dbname, self.user.login, PASSWORD, {}))
