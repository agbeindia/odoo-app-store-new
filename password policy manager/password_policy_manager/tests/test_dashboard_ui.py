# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
"""Password Security dashboard in the real web client (full asset bundles)."""
from odoo.tests import HttpCase, new_test_user, tagged

from .common import PasswordPolicyMixin


@tagged('post_install', '-at_install')
class TestDashboardUI(PasswordPolicyMixin, HttpCase):

    def test_dashboard_cards_open_filtered_list(self):
        self.set_policy(expiry=True, days=30)
        user = new_test_user(self.env, login='ppm_dash_expired', groups='base.group_user')
        self.set_password_age(user, 31)
        # the administrator running the test must not be sent to the change page
        self.set_password_age(self.env.ref('base.user_admin'), 0)
        code = """
            const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
            async function waitFor(check, label) {
                for (let i = 0; i < 100; i++) {
                    const result = check();
                    if (result) {
                        return result;
                    }
                    await sleep(200);
                }
                throw new Error('dashboard UI test: timeout waiting for ' + label);
            }
            (async () => {
                const card = await waitFor(
                    () => document.querySelector('.o_ppm_card[data-key="expired"]'), 'expired card');
                const value = parseInt(card.querySelector('.o_ppm_card_value').textContent);
                if (!(value >= 1)) {
                    throw new Error('dashboard UI test: expired count is ' + value);
                }
                await waitFor(() => document.querySelector('.o_ppm_compliance'), 'compliance');
                card.click();
                await waitFor(() => [...document.querySelectorAll('.o_list_view .o_data_row')]
                    .some((row) => row.textContent.includes('ppm_dash_expired')), 'expired user in list');
                const facets = [...document.querySelectorAll('.o_searchview_facet')].map((f) => f.textContent);
                if (!facets.some((f) => f.includes('Expired'))) {
                    throw new Error('dashboard UI test: Expired filter not applied: ' + facets);
                }
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-password_policy_manager.action_password_policy_dashboard',
                        code, login='admin', timeout=90)
