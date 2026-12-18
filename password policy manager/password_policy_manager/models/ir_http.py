# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
import werkzeug.exceptions

from odoo import SUPERUSER_ID, http, models
from odoo.http import request

from .res_users import BLOCKING_STATUSES, STATUS_WARNING

PASSWORD_CHANGE_URL = '/web/password/change'

# Paths a user who must change the password can still reach: the password
# pages themselves, logout and what those pages need to render.
ALLOWED_PATH_PREFIXES = (
    '/web/password/',
    '/web/session/logout',
    '/web/assets/',
    '/web/static/',
    '/web/image',
    '/web/binary/company_logo',
    '/web/webclient/translations',
    '/website/translations',
    '/web/health',
    '/favicon.ico',
    '/robots.txt',
    '/web/manifest.webmanifest',
    '/web/service-worker.js',
)

# Session key: the user chose "Remind me later" on the expiry warning page.
SESSION_WARNED_KEY = 'password_policy_warned'


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _get_translation_frontend_modules_name(cls):
        """Load this module's translations on the signup, reset and password pages."""
        return super()._get_translation_frontend_modules_name() + ['password_policy_manager']

    @classmethod
    def _pre_dispatch(cls, rule, args):
        super()._pre_dispatch(rule, args)
        cls._password_policy_guard(rule)

    @classmethod
    def _password_policy_guard(cls, rule):
        """Send logged-in users whose password must change to the change page.

        Runs on every routed request of a logged-in browser session (also
        ``auth='none'`` routes such as the web client ``/odoo``), so an expired
        password or a change required by an administrator takes effect at once,
        even in a session opened before. Page requests are redirected; RPC
        requests get a "session expired" error, which makes the web client
        reload the page and land on the change page.

        The expiry warning (not blocking) is shown once per session, on the
        first HTML page requested.
        """
        session = request.session
        uid = session.uid
        if not uid or not request.db:
            return
        httprequest = request.httprequest
        if httprequest.path.startswith(ALLOWED_PATH_PREFIXES):
            return
        Users = request.env(user=SUPERUSER_ID, su=True)['res.users']
        status, _days_left = Users._password_policy_status(uid)
        if not status:
            return

        is_http = rule.endpoint.routing.get('type') == 'http'
        if status in BLOCKING_STATUSES:
            if not is_http:
                raise http.SessionExpiredException("Password change required")
            werkzeug.exceptions.abort(cls._password_policy_redirect())
        elif (status == STATUS_WARNING and is_http
              and httprequest.method == 'GET'
              and not session.get(SESSION_WARNED_KEY)
              and httprequest.accept_mimetypes.accept_html):
            werkzeug.exceptions.abort(cls._password_policy_redirect())

    @classmethod
    def _password_policy_redirect(cls):
        httprequest = request.httprequest
        target = httprequest.full_path.rstrip('?') if httprequest.method == 'GET' else None
        if target:
            return request.redirect_query(PASSWORD_CHANGE_URL, {'redirect': target})
        return request.redirect(PASSWORD_CHANGE_URL)
