# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Live password checklist on the signup / reset password pages."""
import json

from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged

from ..models.password_complexity import (
    PARAM_COMPLEXITY_ENABLED,
    PARAM_MIN_LENGTH,
    PARAM_REQUIRE_LOWERCASE,
    PARAM_REQUIRE_NUMBER,
    PARAM_REQUIRE_SPECIAL,
    PARAM_REQUIRE_UPPERCASE,
)

COMPONENT_XPATH = "//owl-component[@name='password_complexity_checklist']"

# Runs in the real signup page (headless Chrome, full frontend assets).
CHECKLIST_JS = """
(async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    async function waitFor(check, label) {
        for (let i = 0; i < 75; i++) {
            if (check()) {
                return;
            }
            await sleep(200);
        }
        console.error('password checklist UI test: timeout waiting for ' + label);
    }
    const input = document.querySelector('input[name=password]');
    const popover = () => document.querySelector('.o_pcm_popover');
    const checklist = () => document.querySelector('.o_pcm_checklist');
    const pending = () => [...document.querySelectorAll('.o_pcm_rule:not(.o_pcm_met)')]
        .map((li) => li.dataset.rule).sort().join(',');
    const type = (value) => {
        input.value = value;
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const expectPending = async (expected, label) => {
        await waitFor(() => pending() === expected, label + ' -> pending [' + expected + '], got [' + pending() + ']');
    };

    await waitFor(() => popover(), 'checklist mounted');
    if (popover().classList.contains('o_pcm_visible')) {
        console.error('checklist must be hidden before the field is focused');
    }
    input.focus();
    await waitFor(() => popover().classList.contains('o_pcm_visible'), 'visible on focus');
    await expectPending('length,lowercase,number,special,uppercase', 'empty');

    type('a');
    await expectPending('length,number,special,uppercase', 'a');
    type('aA');
    await expectPending('length,number,special', 'aA');
    type('aA1');
    await expectPending('length,special', 'aA1');
    type('aA1 ');   // whitespace is not a special character
    await expectPending('length,special', 'aA1 ');
    type('aA1 @');
    await expectPending('length', 'aA1 @');
    if (!input.validity.customError) {
        console.error('form submit must be blocked while rules are missing');
    }
    await waitFor(() => checklist().dataset.level === 'medium', 'medium level');
    await waitFor(() => document.querySelector('.o_pcm_count').textContent.trim() === '4/5', 'count 4/5');

    type('Ashish@123');
    await expectPending('', 'Ashish@123');
    await waitFor(() => checklist().classList.contains('o_pcm_done'), 'done state');
    await waitFor(() => document.querySelector('.o_pcm_progress_bar').style.width === '100%', 'bar 100%');
    if (input.validity.customError) {
        console.error('form submit must be allowed once all rules are met');
    }

    type('Ashish123');   // breaking a rule again brings it back
    await expectPending('special', 'Ashish123');

    input.blur();
    await waitFor(() => !popover().classList.contains('o_pcm_visible'), 'hidden on blur');
    await waitFor(() => input.classList.contains('is-invalid'), 'invalid border on blur');
    console.log('test successful');
})();
"""


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestSignupChecklist(HttpCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env['ir.config_parameter'].sudo()
        self.icp.set_param('auth_signup.invitation_scope', 'b2c')
        self.icp.set_param('auth_signup.reset_password', 'True')
        self.set_policy(enabled=True)

    def set_policy(self, enabled=True, min_length=8):
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, str(enabled))
        self.icp.set_param(PARAM_MIN_LENGTH, str(min_length))
        for param in (PARAM_REQUIRE_UPPERCASE, PARAM_REQUIRE_LOWERCASE,
                      PARAM_REQUIRE_NUMBER, PARAM_REQUIRE_SPECIAL):
            self.icp.set_param(param, 'True')

    def get_component(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        nodes = html.fromstring(response.content).xpath(COMPONENT_XPATH)
        return nodes[0] if nodes else None

    def test_signup_page_has_policy(self):
        self.set_policy(min_length=10)
        component = self.get_component('/web/signup')
        self.assertIsNotNone(component, "checklist missing on /web/signup")
        props = json.loads(component.get('props'))
        self.assertEqual(props['selector'], 'input[name=password]')
        self.assertEqual(props['policy'], {
            'enabled': True,
            'min_length': 10,
            'require_uppercase': True,
            'require_lowercase': True,
            'require_number': True,
            'require_special': True,
        })

    def test_no_checklist_when_policy_disabled(self):
        self.set_policy(enabled=False)
        self.assertIsNone(self.get_component('/web/signup'))

    def test_reset_password_page_has_checklist(self):
        user = new_test_user(self.env, login='pcm_reset_ui', password='Ashish@123')
        partner = user.partner_id.sudo()
        partner.signup_prepare(signup_type='reset')
        token = partner._generate_signup_token()
        self.assertIsNotNone(self.get_component('/web/reset_password?token=%s' % token))

    def test_live_checklist_in_browser(self):
        self.browser_js('/web/signup', CHECKLIST_JS, ready='', timeout=60)
