# -*- coding: utf-8 -*-
"""Real web client checks (full asset bundles, headless Chrome).

The Hoot unit tests load every bundle at once, so they cannot catch a patch
that breaks in the real backend (e.g. importing a lazy-loaded view from
web.assets_backend). These tests open the real web client: any JavaScript
error at load time fails them.
"""
import odoo.tests

from odoo.addons.agbe_web_auto_refresh.models.res_config_settings import (
    PARAM_ENABLED,
    PARAM_INTERVAL,
)

WAIT_JS = """
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    async function waitFor(check, seconds, label) {
        for (let i = 0; i < seconds * 5; i++) {
            if (check()) {
                return;
            }
            await sleep(200);
        }
        console.error('agbe_web_auto_refresh UI test: timeout waiting for ' + label);
        throw new Error(label);
    }
    async function webClientEnv() {
        await waitFor(() => odoo.__WOWL_DEBUG__?.root?.env, 15, 'web client');
        return odoo.__WOWL_DEBUG__.root.env;
    }
"""


@odoo.tests.tagged('post_install', '-at_install')
class TestAutoRefreshUi(odoo.tests.HttpCase):

    def setUp(self):
        super().setUp()
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_ENABLED, 'True')
        icp.set_param(PARAM_INTERVAL, '5')

    def test_form_refreshes_in_real_web_client(self):
        partner = self.env['res.partner'].create({'name': 'Auto Refresh Before'})
        code = WAIT_JS + """
            (async () => {
                const input = () => document.querySelector('.o_field_widget[name=name] input, .o_field_widget[name=name] textarea');
                const env = await webClientEnv();
                await waitFor(() => input() && input().value === 'Auto Refresh Before', 15, 'form');
                if (!env.services.auto_refresh.enabled) {
                    throw new Error('auto_refresh service not enabled');
                }
                await env.services.orm.write('res.partner', [%(id)s], { name: 'Auto Refresh After' });
                await waitFor(() => input().value === 'Auto Refresh After', 20, 'refresh');
                console.log('test successful');
            })();
        """ % {'id': partner.id}
        self.browser_js(f'/odoo/action-base.action_partner_form/{partner.id}', code, login='admin', timeout=90)

    def test_pivot_lazy_bundle_refreshes(self):
        """Pivot is in web.assets_backend_lazy: its patch must load there."""
        code = WAIT_JS + """
            (async () => {
                const env = await webClientEnv();
                await env.services.action.doAction({
                    type: 'ir.actions.act_window',
                    res_model: 'res.partner',
                    views: [[false, 'pivot']],
                    domain: [['name', '=like', 'AR Pivot %%']],
                });
                const text = () => document.querySelector('.o_pivot_view')?.textContent || '';
                await waitFor(() => document.querySelector('.o_pivot_view'), 15, 'pivot');
                await env.services.orm.create('res.partner', [{ name: 'AR Pivot 1' }, { name: 'AR Pivot 2' }, { name: 'AR Pivot 3' }]);
                await waitFor(() => /Total\\s*3(\\D|$)/.test(text()), 20, 'pivot refresh');
                console.log('test successful');
            })();
        """
        self.browser_js('/odoo/action-base.action_partner_form', code, login='admin', timeout=90)

    def test_notification_and_conflict_in_real_web_client(self):
        partner = self.env['res.partner'].create({'name': 'AR Conflict'})
        code = WAIT_JS + """
            (async () => {
                const input = () => document.querySelector('.o_field_widget[name=name] input, .o_field_widget[name=name] textarea');
                const notification = (type) => document.querySelector(`.o_notification:has(.bg-${type})`);
                const env = await webClientEnv();
                await waitFor(() => input() && input().value === 'AR Conflict', 15, 'form');

                // Green notification after a refresh that brought a change.
                await env.services.orm.write('res.partner', [%(id)s], { name: 'AR Conflict v2' });
                await waitFor(() => input().value === 'AR Conflict v2', 20, 'refresh');
                await waitFor(() => /AR Conflict v2 updated by you/.test(notification('success')?.textContent || ''), 10, 'green notification');

                // Unsaved local change + change saved on the server: warning, local text kept.
                input().value = 'Mine';
                input().dispatchEvent(new Event('input', { bubbles: true }));
                input().dispatchEvent(new Event('change', { bubbles: true }));
                input().blur();
                await env.services.orm.write('res.partner', [%(id)s], { name: 'Theirs' });
                await waitFor(() => notification('warning'), 20, 'conflict alert');
                const text = notification('warning').textContent;
                if (!/changed this record/.test(text) || !/Name: AR Conflict v2 → Theirs/.test(text)) {
                    throw new Error('unexpected conflict text: ' + text);
                }
                if (input().value !== 'Mine') {
                    throw new Error('unsaved change lost');
                }
                [...notification('warning').querySelectorAll('button')].find((b) => /Show latest/.test(b.textContent)).click();
                await waitFor(() => input().value === 'Theirs', 10, 'show latest');
                console.log('test successful');
            })();
        """ % {'id': partner.id}
        self.browser_js(f'/odoo/action-base.action_partner_form/{partner.id}', code, login='admin', timeout=120)
