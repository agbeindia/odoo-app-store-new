# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.agbe_web_auto_refresh.models.res_config_settings import (
    PARAM_ENABLED,
    PARAM_INTERVAL,
    PARAM_MODEL_SCOPE,
    PARAM_MODELS,
    PARAM_NOTIFY,
    PARAM_CONFLICT,
)

ALL = {'model_scope': 'all', 'models': [], 'notify_changes': True, 'conflict_alert': True}


@tagged('post_install', '-at_install')
class TestAutoRefreshSettings(TransactionCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env['ir.config_parameter'].sudo()

    def _session_info(self, user=None):
        env = self.env(user=user) if user else self.env
        values = env['ir.http']._get_auto_refresh_session_values()
        return {} if values is None else {'auto_refresh': values}

    def test_defaults_when_not_configured(self):
        self.icp.search([('key', 'in', [
            PARAM_ENABLED, PARAM_INTERVAL, PARAM_MODEL_SCOPE, PARAM_MODELS,
            PARAM_NOTIFY, PARAM_CONFLICT,
        ])]).unlink()
        settings = self.env['res.config.settings'].create({})
        self.assertTrue(settings.auto_refresh_enabled)
        self.assertEqual(settings.auto_refresh_interval, 30)
        self.assertEqual(settings.auto_refresh_model_scope, 'all')
        self.assertFalse(settings.auto_refresh_model_ids)
        self.assertTrue(settings.auto_refresh_notify_changes)
        self.assertTrue(settings.auto_refresh_conflict_alert)
        self.assertEqual(self._session_info()['auto_refresh'],
                         {'enabled': True, 'interval': 30, **ALL})

    def test_disable_and_zero_interval_are_stored(self):
        self.env['res.config.settings'].create({
            'auto_refresh_enabled': False,
            'auto_refresh_interval': 0,
        }).execute()
        self.assertEqual(self.icp.get_param(PARAM_ENABLED), 'False')
        self.assertEqual(self.icp.get_param(PARAM_INTERVAL), '0')
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.auto_refresh_enabled)
        self.assertEqual(settings.auto_refresh_interval, 0)
        self.assertEqual(self._session_info()['auto_refresh'], {'enabled': False, 'interval': 0, **ALL})

    def test_custom_interval(self):
        self.env['res.config.settings'].create({
            'auto_refresh_enabled': True,
            'auto_refresh_interval': 60,
        }).execute()
        self.assertEqual(self._session_info()['auto_refresh'], {'enabled': True, 'interval': 60, **ALL})

    def test_invalid_interval_rejected(self):
        for value in (-1, 1, 4):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.env['res.config.settings'].create({'auto_refresh_interval': value})

    def test_garbage_parameter_falls_back_to_default(self):
        self.icp.set_param(PARAM_INTERVAL, 'abc')
        self.assertEqual(self._session_info()['auto_refresh']['interval'], 30)

    def test_notification_options_stored(self):
        self.env['res.config.settings'].create({
            'auto_refresh_notify_changes': False,
            'auto_refresh_conflict_alert': False,
        }).execute()
        self.assertEqual(self.icp.get_param(PARAM_NOTIFY), 'False')
        self.assertEqual(self.icp.get_param(PARAM_CONFLICT), 'False')
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.auto_refresh_notify_changes)
        self.assertFalse(settings.auto_refresh_conflict_alert)
        values = self._session_info()['auto_refresh']
        self.assertFalse(values['notify_changes'])
        self.assertFalse(values['conflict_alert'])

    def _models(self, *names):
        return self.env['ir.model'].search([('model', 'in', names)])

    def test_selected_models_stored_as_names(self):
        self.env['res.config.settings'].create({
            'auto_refresh_model_scope': 'selected',
            'auto_refresh_model_ids': [(6, 0, self._models('res.partner', 'res.users').ids)],
        }).execute()
        self.assertEqual(self.icp.get_param(PARAM_MODEL_SCOPE), 'selected')
        self.assertEqual(self.icp.get_param(PARAM_MODELS), 'res.partner,res.users')
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.auto_refresh_model_scope, 'selected')
        self.assertEqual(settings.auto_refresh_model_ids, self._models('res.partner', 'res.users'))
        values = self._session_info()['auto_refresh']
        self.assertEqual(values['model_scope'], 'selected')
        self.assertEqual(values['models'], ['res.partner', 'res.users'])

    def test_except_models(self):
        self.env['res.config.settings'].create({
            'auto_refresh_model_scope': 'except',
            'auto_refresh_model_ids': [(6, 0, self._models('res.partner').ids)],
        }).execute()
        values = self._session_info()['auto_refresh']
        self.assertEqual(values['model_scope'], 'except')
        self.assertEqual(values['models'], ['res.partner'])

    def test_back_to_all_models_forgets_the_list(self):
        self.env['res.config.settings'].create({
            'auto_refresh_model_scope': 'selected',
            'auto_refresh_model_ids': [(6, 0, self._models('res.partner').ids)],
        }).execute()
        self.env['res.config.settings'].create({
            'auto_refresh_model_scope': 'all',
            'auto_refresh_model_ids': [(6, 0, self._models('res.partner').ids)],
        }).execute()
        self.assertEqual(self._session_info()['auto_refresh']['models'], [])

    def test_selected_scope_needs_a_model(self):
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'auto_refresh_model_scope': 'selected'})
        # Allowed while the feature is off, and for "all except" (= all models).
        self.env['res.config.settings'].create({
            'auto_refresh_enabled': False,
            'auto_refresh_model_scope': 'selected',
        })
        self.env['res.config.settings'].create({
            'auto_refresh_enabled': True,
            'auto_refresh_model_scope': 'except',
        })

    def test_unknown_models_and_scope_are_ignored(self):
        self.icp.set_param(PARAM_MODEL_SCOPE, 'garbage')
        self.icp.set_param(PARAM_MODELS, 'res.partner')
        self.assertEqual(self._session_info()['auto_refresh']['model_scope'], 'all')
        # A model whose module was uninstalled is dropped from the settings form.
        self.icp.set_param(PARAM_MODEL_SCOPE, 'selected')
        self.icp.set_param(PARAM_MODELS, 'res.partner,x_no.such.model')
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.auto_refresh_model_ids, self._models('res.partner'))

    def test_uninstall_hook_removes_parameters(self):
        from odoo.addons.agbe_web_auto_refresh import _uninstall_hook
        self.icp.set_param(PARAM_INTERVAL, '45')
        self.icp.set_param(PARAM_MODELS, 'res.partner')
        self.icp.set_param('agbe_web_auto_refresh_other', 'keep')  # not ours: kept
        _uninstall_hook(self.env)
        self.assertFalse(self.icp.search([('key', '=like', 'agbe_web_auto_refresh.%')]))
        self.assertEqual(self.icp.get_param('agbe_web_auto_refresh_other'), 'keep')

    def test_not_sent_to_portal_users(self):
        portal = self.env['res.users'].create({
            'name': 'Portal Auto Refresh',
            'login': 'portal_auto_refresh',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        self.assertNotIn('auto_refresh', self._session_info(portal))


@tagged('post_install', '-at_install')
class TestAutoRefreshSessionInfo(HttpCase):

    def test_session_info_route(self):
        self.env['ir.config_parameter'].sudo().set_param(PARAM_INTERVAL, '45')
        self.authenticate('admin', 'admin')
        res = self.make_jsonrpc_request('/web/session/get_session_info')
        self.assertEqual(res['auto_refresh'], {'enabled': True, 'interval': 45, **ALL})
