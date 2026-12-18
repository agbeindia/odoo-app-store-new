# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from urllib.parse import urlencode

from odoo import SUPERUSER_ID, http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request

from odoo.addons.auth_signup.controllers.main import AuthSignupHome

from ..models.ir_http import PASSWORD_CHANGE_URL, SESSION_WARNED_KEY
from ..models.res_users import BLOCKING_STATUSES


class PasswordPolicyController(http.Controller):

    def _safe_redirect(self, redirect):
        """Local URL to go to after the password page (never an external one)."""
        if (redirect and redirect.startswith('/') and not redirect.startswith('//')
                and not redirect.startswith('/web/password/') and '\\' not in redirect):
            return redirect
        if request.env.user._is_internal():
            return '/odoo'
        if 'portal.mixin' in request.env.registry:
            return '/my'
        return '/'

    def _status(self):
        Users = request.env(user=SUPERUSER_ID, su=True)['res.users']
        return Users._password_policy_status(request.session.uid)

    @http.route(PASSWORD_CHANGE_URL, type='http', auth='user', methods=['GET', 'POST'], sitemap=False)
    def password_change(self, redirect=None, **post):
        status, days_left = self._status()
        if not status:
            return request.redirect(self._safe_redirect(redirect))

        values = {
            'status': status,
            'blocking': status in BLOCKING_STATUSES,
            'days_left': days_left,
            'redirect': redirect or '',
            'skip_url': '/web/password/skip?' + urlencode({'redirect': redirect or ''}),
            'login': request.env.user.login,
            'error': None,
            'password_complexity_policy': _complexity_policy_for_checklist(),
        }
        if request.httprequest.method == 'POST':
            values['error'] = self._change_password(
                post.get('old_password'), post.get('new_password'), post.get('confirm_password'))
            if not values['error']:
                return request.redirect(self._safe_redirect(redirect))

        response = request.render('password_policy_manager.password_change_page', values)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    def _change_password(self, old, new, confirm):
        """Change the password of the current user; return an error message or None."""
        _ = request.env._
        if not old or not new or not confirm:
            return _("Please fill in all the fields.")
        if new != confirm:
            return _("The new password and its confirmation must be identical.")
        if old == new:
            return _("The new password must be different from the current password.")
        try:
            request.env['res.users'].change_password(old, new)
        except AccessDenied as e:
            message = e.args[0] if e.args else ''
            if not message or message == AccessDenied().args[0]:
                message = _("The current password you entered is incorrect.")
            return message
        except UserError as e:
            return e.args[0]
        # The password is part of the session token: refresh it so the user
        # stays logged in (same as the portal security page).
        request.session.session_token = request.env.user._compute_session_token(request.session.sid)
        request.session.pop(SESSION_WARNED_KEY, None)
        return None

    @http.route('/web/password/skip', type='http', auth='user', methods=['GET'], sitemap=False)
    def password_skip(self, redirect=None, **kw):
        """'Remind me later' on the expiry warning (not for expired passwords)."""
        status, _days_left = self._status()
        if status in BLOCKING_STATUSES:
            return request.redirect_query(PASSWORD_CHANGE_URL, {'redirect': redirect or ''})
        request.session[SESSION_WARNED_KEY] = True
        return request.redirect(self._safe_redirect(redirect))


def _complexity_policy_for_checklist():
    """Complexity rules for the live checklist, or False when they are off.

    Only the rules (no user data). The server-side check in
    ``res.users._set_password`` stays the real enforcement.
    """
    policy = request.env['res.users'].sudo()._get_password_complexity_policy()
    return policy if policy['enabled'] else False


class PasswordPolicyAuthSignupHome(AuthSignupHome):

    def get_auth_signup_config(self):
        """Expose the complexity rules to the signup / reset password pages."""
        config = super().get_auth_signup_config()
        config['password_complexity_policy'] = _complexity_policy_for_checklist()
        return config
