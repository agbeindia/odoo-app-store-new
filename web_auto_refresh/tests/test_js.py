# -*- coding: utf-8 -*-
import odoo.tests

from odoo.addons.web.tests.test_js import unit_test_error_checker


@odoo.tests.tagged('post_install', '-at_install')
class TestAutoRefreshJs(odoo.tests.HttpCase):

    def test_auto_refresh_unit(self):
        self.browser_js(
            '/web/tests?headless&loglevel=2&preset=desktop&timeout=15000'
            '&filter=auto_refresh',
            "", "",
            login='admin',
            timeout=1800,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=unit_test_error_checker,
        )
