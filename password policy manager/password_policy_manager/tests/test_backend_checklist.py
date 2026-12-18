# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Live password checklist in the backend "Change Password" dialogs.

Runs in the real web client (headless Chrome, full asset bundles).
"""
from odoo.tests import HttpCase, new_test_user, tagged

from ..models.password_complexity import PARAM_COMPLEXITY_ENABLED, PARAM_MIN_LENGTH

HELPERS_JS = """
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
        console.error('backend checklist UI test: timeout waiting for ' + label);
    }
    async function actionService() {
        await waitFor(() => odoo.__WOWL_DEBUG__?.root?.env, 'web client');
        return odoo.__WOWL_DEBUG__.root.env.services.action;
    }
    const checklist = () => document.querySelector('.o_pcm_backend_popover .o_pcm_checklist');
    const pending = () => [...document.querySelectorAll('.o_pcm_backend_popover .o_pcm_rule:not(.o_pcm_met)')]
        .map((li) => li.dataset.rule).sort().join(',');
    const type = (input, value) => {
        input.value = value;
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };
    async function checkLiveChecklist(getInput, label) {
        await waitFor(() => getInput(), label + ': password input');
        const input = getInput();
        input.focus();
        await waitFor(() => checklist(), label + ': popover on focus');
        await waitFor(() => pending() === 'length,lowercase,number,special,uppercase', label + ': all pending');
        type(input, 'ashish');
        await waitFor(() => pending() === 'length,number,special,uppercase', label + ': lowercase met, got ' + pending());
        type(input, 'Ashish1');
        await waitFor(() => pending() === 'length,special', label + ': upper+number met, got ' + pending());
        await waitFor(() => checklist().dataset.level === 'medium', label + ': medium');
        // _change_password strips the password: trailing spaces must not count
        type(input, 'Abcd@12   ');
        await waitFor(() => pending() === 'length', label + ': trailing spaces ignored, got ' + pending());
        type(input, 'Ashish@123');
        await waitFor(() => pending() === '' && checklist().classList.contains('o_pcm_done'), label + ': done');
        await waitFor(() => document.querySelector('.o_pcm_backend_popover .o_pcm_count').textContent.trim() === '5/5', label + ': 5/5');
        input.blur();
        await waitFor(() => !checklist(), label + ': closed on blur');
    }
"""


@tagged('post_install', '-at_install', 'password_policy_manager')
class TestBackendChecklist(HttpCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env['ir.config_parameter'].sudo()
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        self.user = new_test_user(self.env, login='pcm_backend_user', password='weakpass1')
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'True')
        self.icp.set_param(PARAM_MIN_LENGTH, '8')

    def test_own_password_dialog(self):
        code = HELPERS_JS + """
            (async () => {
                const action = await actionService();
                // not awaited: we wait for the dialog's input instead
                action.doAction({
                    type: 'ir.actions.act_window',
                    res_model: 'change.password.own',
                    views: [[false, 'form']],
                    target: 'new',
                });
                await checkLiveChecklist(
                    () => document.querySelector('.modal .o_field_widget[name=new_password] input'),
                    'own password');
                if (!failed) {
                    console.log('test successful');
                }
            })();
        """
        self.browser_js('/odoo', code, login='admin', timeout=90)

    def test_admin_change_password_wizard(self):
        code = HELPERS_JS + """
            (async () => {
                const action = await actionService();
                action.doAction('base.change_password_wizard_action', {
                    additionalContext: { active_model: 'res.users', active_ids: [%(user_id)s] },
                });
                await waitFor(() => document.querySelector('.modal .o_data_row td[name=new_passwd]'), 'wizard row');
                document.querySelector('.modal .o_data_row td[name=new_passwd]').click();
                await checkLiveChecklist(
                    () => document.querySelector('.modal .o_data_row .o_field_widget[name=new_passwd] input'),
                    'admin wizard');
                if (!failed) {
                    console.log('test successful');
                }
            })();
        """ % {'user_id': self.user.id}
        self.browser_js('/odoo', code, login='admin', timeout=90)

    def test_no_checklist_when_policy_disabled(self):
        self.icp.set_param(PARAM_COMPLEXITY_ENABLED, 'False')
        code = HELPERS_JS + """
            (async () => {
                const action = await actionService();
                action.doAction({
                    type: 'ir.actions.act_window',
                    res_model: 'change.password.own',
                    views: [[false, 'form']],
                    target: 'new',
                });
                const getInput = () => document.querySelector('.modal .o_field_widget[name=new_password] input');
                await waitFor(() => getInput(), 'password input');
                getInput().focus();
                type(getInput(), 'abc');
                await sleep(600);
                if (checklist()) {
                    console.error('checklist must not be shown when the policy is disabled');
                } else if (getInput().type !== 'password') {
                    console.error('field must stay a masked password input');
                } else {
                    console.log('test successful');
                }
            })();
        """
        self.browser_js('/odoo', code, login='admin', timeout=90)
