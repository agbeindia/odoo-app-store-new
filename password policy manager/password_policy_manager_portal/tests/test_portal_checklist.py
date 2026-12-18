# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Portal security page (/my/security): live checklist and server-side check."""
import json

from lxml import html

from odoo import http
from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.password_policy_manager.models.password_complexity import (
    PARAM_COMPLEXITY_ENABLED,
    PARAM_MIN_LENGTH,
)

COMPONENT_XPATH = "//owl-component[@name='password_complexity_checklist']"
POLICY_HEADER = "Password does not meet the configured security policy."

PORTAL_JS = """
(async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    let failed = false;
    async function waitFor(check, label) {
        for (let i = 0; i < 75; i++) {
            if (check()) {
                return;
            }
            await sleep(200);
        }
        failed = true;
        console.error('portal checklist UI test: timeout waiting for ' + label);
    }
    const input = document.querySelector('input[name=new1]');
    const popover = () => document.querySelector('.o_pcm_popover');
    const checklist = () => document.querySelector('.o_pcm_checklist');
    const pending = () => [...document.querySelectorAll('.o_pcm_rule:not(.o_pcm_met)')]
        .map((li) => li.dataset.rule).sort().join(',');
    const type = (value) => {
        input.value = value;
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };

    await waitFor(() => popover(), 'checklist mounted');
    input.focus();
    await waitFor(() => popover().classList.contains('o_pcm_visible'), 'visible on focus');
    await waitFor(() => pending() === 'length,lowercase,number,special,uppercase', 'all pending');
    type('Abcd@12');
    await waitFor(() => pending() === 'length', '7 chars: only length pending, got ' + pending());
    // the portal strips the password: trailing spaces must not count
    type('Abcd@12   ');
    await waitFor(() => pending() === 'length', 'trailing spaces ignored, got ' + pending());
    type('Abcd@123');
    await waitFor(() => checklist().classList.contains('o_pcm_done'), 'done');
    if (input.validity.customError) {
        failed = true;
        console.error('form submit must be allowed once all rules are met');
    }
    input.blur();
    await waitFor(() => !popover().classList.contains('o_pcm_visible'), 'hidden on blur');
    if (!failed) {
        console.log('test successful');
    }
})();
"""


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestPortalChecklist(HttpCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env['ir.config_parameter'].sudo()
        # created while the policy is off: its password is its login
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        self.portal_user = new_test_user(self.env, login='pcm_portal', groups='base.group_portal')
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'True')
        self.icp.set_param(PARAM_MIN_LENGTH, '8')

    def get_component(self):
        response = self.url_open('/my/security')
        self.assertEqual(response.status_code, 200)
        nodes = html.fromstring(response.content).xpath(COMPONENT_XPATH)
        return nodes[0] if nodes else None

    def change_password(self, new):
        return self.url_open('/my/security', data={
            'old': 'pcm_portal',
            'new1': new,
            'new2': new,
            'csrf_token': http.Request.csrf_token(self),
        })

    def assertCanLogin(self, password):
        self.env['res.users'].authenticate(
            {'login': 'pcm_portal', 'password': password, 'type': 'password'}, {'interactive': False})

    def test_security_page_has_checklist(self):
        self.authenticate('pcm_portal', 'pcm_portal')
        component = self.get_component()
        self.assertIsNotNone(component, "checklist missing on /my/security")
        props = json.loads(component.get('props'))
        self.assertEqual(props['selector'], 'input[name=new1]')
        self.assertTrue(props['trim'])
        self.assertEqual(props['policy']['min_length'], 8)

    def test_no_checklist_when_policy_disabled(self):
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        self.authenticate('pcm_portal', 'pcm_portal')
        self.assertIsNone(self.get_component())

    def test_weak_password_rejected_by_server(self):
        self.authenticate('pcm_portal', 'pcm_portal')
        response = self.change_password('ashish123')
        self.assertEqual(response.status_code, 200)
        self.assertIn(POLICY_HEADER, response.text)
        self.assertNotIn('ashish123', response.text)
        self.assertCanLogin('pcm_portal')

    def test_strong_password_accepted(self):
        self.authenticate('pcm_portal', 'pcm_portal')
        response = self.change_password('Ashish@123')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(POLICY_HEADER, response.text)
        self.assertCanLogin('Ashish@123')
        with self.assertRaises(AccessDenied):
            self.assertCanLogin('pcm_portal')

    def test_live_checklist_in_browser(self):
        self.browser_js('/my/security', PORTAL_JS, ready='', login='pcm_portal', timeout=60)
