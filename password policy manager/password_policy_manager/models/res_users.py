# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
import contextvars
import logging
import math
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessDenied, AccessError, ValidationError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

PARAM_PREFIX = 'password_policy_manager.'
PARAM_EXPIRY_ENABLED = PARAM_PREFIX + 'expiry_enabled'
PARAM_EXPIRY_DAYS = PARAM_PREFIX + 'expiry_days'
PARAM_WARNING_DAYS = PARAM_PREFIX + 'warning_days'
PARAM_REMINDER_EMAIL = PARAM_PREFIX + 'reminder_email'
PARAM_HISTORY_ENABLED = PARAM_PREFIX + 'history_enabled'
PARAM_HISTORY_COUNT = PARAM_PREFIX + 'history_count'
PARAM_EXPIRY_START = PARAM_PREFIX + 'expiry_start'

DEFAULT_EXPIRY_DAYS = 90
DEFAULT_WARNING_DAYS = '7,3,1'
DEFAULT_HISTORY_COUNT = 5
MAX_HISTORY_COUNT = 24

# Status returned by _password_policy_status()
STATUS_RESET = 'reset'        # an administrator required a password change
STATUS_EXPIRED = 'expired'    # the password is older than the expiry period
STATUS_WARNING = 'warning'    # the password expires within the warning period
BLOCKING_STATUSES = (STATUS_RESET, STATUS_EXPIRED)

# Set while Odoo re-hashes legacy plaintext passwords (res.users init()):
# those are not new passwords, the policy must not check or record them.
_skip_policy = contextvars.ContextVar('password_policy_manager_skip', default=False)


def parse_warning_days(value):
    """Parse ``"7, 3, 1"`` into ``[7, 3, 1]`` (unique, positive, descending).

    :raise ValueError: if a value is not a positive whole number
    """
    days = set()
    for part in (value or '').replace(';', ',').split(','):
        part = part.strip()
        if not part:
            continue
        number = int(part)  # ValueError for "abc" or "1.5"
        if number < 1:
            raise ValueError(part)
        days.add(number)
    return sorted(days, reverse=True)


def _to_bool(value):
    return str(value).strip().lower() in ('true', '1', 'yes')


def _to_int(value, default, minimum=1, maximum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number < minimum:
        return default
    if maximum is not None:
        number = min(number, maximum)
    return number


class ResUsers(models.Model):
    _inherit = 'res.users'

    password_last_change = fields.Datetime(
        string="Password Last Changed", readonly=True, copy=False,
        groups='base.group_erp_manager',
        help="When the password of this user was last set (by the user or by an "
             "administrator) while Password Policy Manager was installed. Empty: "
             "never changed since then.")
    password_reset_required = fields.Boolean(
        string="Password Change Required", readonly=True, copy=False,
        groups='base.group_erp_manager',
        help="The user must change the password before using Odoo again.")
    password_reset_requested_by_id = fields.Many2one(
        'res.users', string="Change Required By", readonly=True, copy=False,
        groups='base.group_erp_manager', ondelete='set null')
    password_reset_requested_date = fields.Datetime(
        string="Change Required On", readonly=True, copy=False,
        groups='base.group_erp_manager')
    # Last reminder email sent for the current expiry period: the number of
    # days of the warning step ("7", "3", ...) or "0" for the expired notice.
    password_reminder_sent = fields.Char(
        string="Last Expiry Reminder", readonly=True, copy=False,
        groups='base.group_system')

    password_is_set = fields.Boolean(
        string="Has Password", compute='_compute_password_policy_status',
        search='_search_password_is_set', groups='base.group_erp_manager')
    password_expiry_date = fields.Datetime(
        string="Password Expires On", compute='_compute_password_policy_status',
        groups='base.group_erp_manager')
    password_days_left = fields.Integer(
        string="Days Left", compute='_compute_password_policy_status',
        groups='base.group_erp_manager',
        help="Days until the password expires (negative: expired that many days ago).")
    password_policy_state = fields.Selection(
        [
            ('ok', "Compliant"),
            ('expiring', "Expiring Soon"),
            ('expired', "Expired"),
            ('reset', "Change Required"),
            ('not_applicable', "Not Applicable"),
        ],
        string="Password Status", compute='_compute_password_policy_status',
        search='_search_password_policy_state', groups='base.group_erp_manager',
        help="Not Applicable: archived users, users without a password (for example "
             "portal users who did not sign up yet) and the system superuser.")
    password_user_type = fields.Selection(
        [('internal', "Internal"), ('portal', "Portal"), ('other', "Other")],
        string="User Type", compute='_compute_password_user_type',
        groups='base.group_erp_manager')

    # ------------------------------------------------------------------
    # Policy
    # ------------------------------------------------------------------
    @api.model
    def _get_password_policy(self):
        """Return the configured policy as a dict (system parameters)."""
        get = self.env['ir.config_parameter'].sudo().get_param
        try:
            warning_days = parse_warning_days(get(PARAM_WARNING_DAYS, DEFAULT_WARNING_DAYS))
        except ValueError:
            warning_days = parse_warning_days(DEFAULT_WARNING_DAYS)
        start = fields.Datetime.to_datetime(get(PARAM_EXPIRY_START) or False)
        return {
            'expiry_enabled': _to_bool(get(PARAM_EXPIRY_ENABLED, False)),
            'expiry_days': _to_int(get(PARAM_EXPIRY_DAYS), DEFAULT_EXPIRY_DAYS),
            'warning_days': warning_days,
            'reminder_email': _to_bool(get(PARAM_REMINDER_EMAIL, True)),
            'history_enabled': _to_bool(get(PARAM_HISTORY_ENABLED, False)),
            'history_count': _to_int(get(PARAM_HISTORY_COUNT), DEFAULT_HISTORY_COUNT,
                                     maximum=MAX_HISTORY_COUNT),
            # never empty: fall back to "now" (nobody expires yet)
            'start': start or fields.Datetime.now(),
        }

    @api.model
    def _password_expiry_base(self, last_change, policy):
        """Start of the current expiry period.

        The later of the last password change and the moment expiry was
        enabled: enabling expiry never makes existing passwords expire at
        once, every user gets the full period.
        """
        start = policy['start']
        return max(last_change, start) if last_change else start

    @api.model
    def _password_expiry_date(self, last_change, policy):
        return self._password_expiry_base(last_change, policy) + timedelta(days=policy['expiry_days'])

    @api.model
    def _password_days_left(self, expiry_date, now=None):
        now = now or fields.Datetime.now()
        return math.ceil((expiry_date - now).total_seconds() / 86400)

    @api.model
    def _password_policy_status(self, uid, policy=None):
        """Policy status of a logged-in user, checked on every web request.

        One small SQL query (fields readable for every user, no access rights
        involved) plus cached system parameters.

        :return: ``(status, days_left)``; status is ``STATUS_RESET``,
                 ``STATUS_EXPIRED``, ``STATUS_WARNING`` or ``None``
        """
        if not uid or uid == SUPERUSER_ID:
            return None, None
        self.env['res.users'].flush_model(['password_last_change', 'password_reset_required', 'active'])
        self.env.cr.execute("""
            SELECT COALESCE(password, '') != '', password_last_change, password_reset_required
              FROM res_users
             WHERE id = %s AND active
        """, [uid])
        row = self.env.cr.fetchone()
        if not row or not row[0]:
            # no password (OAuth, passkey...): nothing to expire or change
            return None, None
        _has_password, last_change, reset_required = row
        if reset_required:
            return STATUS_RESET, None
        policy = policy or self._get_password_policy()
        if not policy['expiry_enabled']:
            return None, None
        now = fields.Datetime.now()
        expiry_date = self._password_expiry_date(last_change, policy)
        days_left = self._password_days_left(expiry_date, now)
        if expiry_date <= now:
            return STATUS_EXPIRED, days_left
        if policy['warning_days'] and expiry_date <= now + timedelta(days=policy['warning_days'][0]):
            return STATUS_WARNING, days_left
        return None, days_left

    # ------------------------------------------------------------------
    # Computed status fields (dashboard, lists, filters)
    # ------------------------------------------------------------------
    def _password_set_ids(self, ids=None):
        if ids is None:
            self.env.cr.execute("SELECT id FROM res_users WHERE COALESCE(password, '') != ''")
        else:
            self.env.cr.execute(
                "SELECT id FROM res_users WHERE COALESCE(password, '') != '' AND id = ANY(%s)",
                [list(ids)])
        return {row[0] for row in self.env.cr.fetchall()}

    @api.depends('password_last_change', 'password_reset_required', 'active', 'share', 'all_group_ids')
    @api.depends_context('uid')
    def _compute_password_policy_status(self):
        policy = self._get_password_policy()
        now = fields.Datetime.now()
        # In a form onchange the records are NewId records: their database id
        # is in _origin (empty for a user that is not saved yet).
        db_ids = {user: user._origin.id for user in self}
        known = [db_id for db_id in db_ids.values() if db_id]
        with_password = self._password_set_ids(known) if known else set()
        portal = self.env.ref('base.group_portal', raise_if_not_found=False)
        warn = timedelta(days=policy['warning_days'][0]) if policy['warning_days'] else None
        for user in self:
            sudo_user = user.sudo()
            has_password = db_ids[user] in with_password
            user.password_is_set = has_password
            in_scope = (
                has_password
                and sudo_user.active
                and db_ids[user] != SUPERUSER_ID
                and (not sudo_user.share or (portal and portal in sudo_user.all_group_ids))
            )
            if policy['expiry_enabled'] and has_password:
                expiry_date = self._password_expiry_date(sudo_user.password_last_change, policy)
                user.password_expiry_date = expiry_date
                user.password_days_left = self._password_days_left(expiry_date, now)
            else:
                expiry_date = False
                user.password_expiry_date = False
                user.password_days_left = 0
            if not in_scope:
                state = 'not_applicable'
            elif sudo_user.password_reset_required:
                state = 'reset'
            elif expiry_date and expiry_date <= now:
                state = 'expired'
            elif expiry_date and warn and expiry_date <= now + warn:
                state = 'expiring'
            else:
                state = 'ok'
            user.password_policy_state = state

    @api.depends('share')
    def _compute_password_user_type(self):
        portal = self.env.ref('base.group_portal', raise_if_not_found=False)
        for user in self:
            sudo_user = user.sudo()
            if not sudo_user.share:
                user.password_user_type = 'internal'
            elif portal and portal in sudo_user.all_group_ids:
                user.password_user_type = 'portal'
            else:
                user.password_user_type = 'other'

    @staticmethod
    def _positive_values(operator, value):
        """Normalise a search on a non-stored field to the set of values wanted."""
        if isinstance(value, (str, bool, int)) or value is None:
            values = [value]
        else:
            values = list(value)
        if operator in ('=', 'in'):
            return set(values), False
        if operator in ('!=', 'not in'):
            return set(values), True
        return None, None

    def _search_password_is_set(self, operator, value):
        values, negate = self._positive_values(operator, value)
        if values is None:
            return NotImplemented
        values = {bool(v) for v in values}
        if negate:
            values = {True, False} - values
        if values == {True, False}:
            return Domain.TRUE
        if not values:
            return Domain.FALSE
        ids = list(self._password_set_ids())
        return Domain('id', 'in' if True in values else 'not in', ids)

    @api.model
    def _password_policy_scope_domain(self):
        """Users the policy applies to: active internal and portal users with
        a password, except the system superuser."""
        domain = (Domain('active', '=', True)
                  & Domain('id', '!=', SUPERUSER_ID)
                  & Domain('password_is_set', '=', True))
        user_types = Domain('share', '=', False)
        portal = self.env.ref('base.group_portal', raise_if_not_found=False)
        if portal:
            user_types |= Domain('all_group_ids', 'in', portal.ids)
        return domain & user_types

    @api.model
    def _password_expired_before_domain(self, moment, policy):
        """Users whose password expiry date is ``<= moment``."""
        threshold = moment - timedelta(days=policy['expiry_days'])
        if policy['start'] > threshold:
            return Domain.FALSE
        return Domain('password_last_change', '=', False) | Domain('password_last_change', '<=', threshold)

    @api.model
    def _password_state_domain(self, state, policy=None, now=None):
        policy = policy or self._get_password_policy()
        now = now or fields.Datetime.now()
        scope = self._password_policy_scope_domain()
        if state == 'not_applicable':
            return ~scope
        if state == 'reset':
            return scope & Domain('password_reset_required', '=', True)
        if policy['expiry_enabled']:
            expired = self._password_expired_before_domain(now, policy)
            warn = policy['warning_days'][0] if policy['warning_days'] else 0
            expired_or_expiring = self._password_expired_before_domain(now + timedelta(days=warn), policy)
        else:
            expired = expired_or_expiring = Domain.FALSE
        domain = scope & Domain('password_reset_required', '=', False)
        if state == 'expired':
            return domain & expired
        if state == 'expiring':
            return domain & expired_or_expiring & ~expired
        if state == 'ok':
            return domain & ~expired_or_expiring
        return Domain.FALSE

    def _search_password_policy_state(self, operator, value):
        values, negate = self._positive_values(operator, value)
        if values is None:
            return NotImplemented
        policy = self._get_password_policy()
        now = fields.Datetime.now()
        domain = Domain.OR(self._password_state_domain(state, policy, now) for state in values)
        return ~domain if negate else domain

    # ------------------------------------------------------------------
    # Password history and change tracking
    # ------------------------------------------------------------------
    def _check_password_history(self, password, count):
        """Raise a ValidationError if ``password`` is the current password or
        one of the last ``count`` passwords of the user."""
        self.ensure_one()
        self.env.cr.execute("SELECT COALESCE(password, '') FROM res_users WHERE id = %s", [self.id])
        current = self.env.cr.fetchone()[0]
        hashes = [current] if current else []
        hashes += self.env['password.policy.history'].sudo().search(
            [('user_id', '=', self.id)], order='id desc', limit=count,
        ).mapped('password_hash')
        ctx = self._crypt_context()
        for hashed in dict.fromkeys(hashes):
            try:
                reused = ctx.verify(password, hashed)
            except ValueError:  # unknown hash format
                continue
            if reused:
                raise ValidationError(self.env._(
                    "This password was used recently. Choose a password that is different "
                    "from the last %(count)s passwords.", count=count))

    def _password_policy_record_change(self, policy):
        """Called after a new password was stored: history, expiry clock,
        reminders and the "change required" flag."""
        self.ensure_one()
        History = self.env['password.policy.history'].sudo()
        if policy['history_enabled']:
            self.env.cr.execute("SELECT password FROM res_users WHERE id = %s", [self.id])
            new_hash = self.env.cr.fetchone()[0]
            History.create({'user_id': self.id, 'password_hash': new_hash})
            History.search([('user_id', '=', self.id)], order='id desc',
                           offset=policy['history_count']).unlink()
        else:
            # do not keep old password hashes when the feature is off
            History.search([('user_id', '=', self.id)]).unlink()

        values = {
            'password_last_change': fields.Datetime.now(),
            'password_reminder_sent': False,
        }
        # A password chosen by the user (own change, reset link, signup) ends
        # a required change; one set by another user (administrator) keeps it,
        # so "set a temporary password + require a change" works.
        set_by_other_user = not self.env.su and self.env.uid != self.id
        if not set_by_other_user:
            values.update({
                'password_reset_required': False,
                'password_reset_requested_by_id': False,
                'password_reset_requested_date': False,
            })
        self.sudo().write(values)

    def _password_history_keep_current(self):
        """Store the current hash before it is replaced, if the user has no
        history yet.

        The history only records passwords set while the feature is on. A
        password set before (user created, or feature enabled later) would
        otherwise be forgotten at the first change and could be set again
        right after.
        """
        self.ensure_one()
        History = self.env['password.policy.history'].sudo()
        if History.search_count([('user_id', '=', self.id)], limit=1):
            return
        self.env.cr.execute("SELECT password FROM res_users WHERE id = %s", [self.id])
        current = self.env.cr.fetchone()[0]
        if current:
            History.create({'user_id': self.id, 'password_hash': current})

    def _set_password(self):
        """Check the complexity rules and the password history before Odoo
        stores a new password, and record the change afterwards.

        ``_set_password`` is the inverse of the ``password`` field: every way
        of setting a new plaintext password ends here (own change, administrator
        wizard, create/write, RPC, signup and reset password). Empty values
        are skipped like in standard Odoo (they cannot be used to log in).
        """
        if _skip_policy.get():
            return super()._set_password()
        policy = self._get_password_policy()
        changed = self.filtered(lambda user: user.password)
        complexity = self._get_password_complexity_policy()
        if complexity['enabled']:
            for password in {user.password for user in changed}:
                self._check_password_complexity(password)
        if policy['history_enabled']:
            for user in changed:
                user._check_password_history(user.password, policy['history_count'])
                user._password_history_keep_current()
        result = super()._set_password()
        for user in changed:
            user._password_policy_record_change(policy)
        return result

    def init(self):
        """Do not check or record passwords re-hashed by the standard init()."""
        token = _skip_policy.set(True)
        try:
            return super().init()
        finally:
            _skip_policy.reset(token)

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    def _check_credentials(self, credential, env):
        """Refuse an expired password for RPC / API logins.

        Interactive (browser) logins still succeed so the user reaches the
        password change page. API keys are separate credentials and keep
        working.
        """
        auth_info = super()._check_credentials(credential, env)
        if not (env or {}).get('interactive', True) and auth_info.get('auth_method') == 'password':
            status, _days = self.sudo()._password_policy_status(self.env.user.id)
            if status in BLOCKING_STATUSES:
                _logger.info("RPC login refused for user #%s: password change required (%s)",
                             self.env.user.id, status)
                raise AccessDenied(self.env._(
                    "Your password must be changed. Log in to Odoo in a web browser to "
                    "change it, or use an API key."))
        return auth_info

    # ------------------------------------------------------------------
    # Administrator actions
    # ------------------------------------------------------------------
    def _check_password_policy_manager(self):
        if not self.env.user.has_group('base.group_erp_manager'):
            raise AccessError(self.env._("Only user administrators (Access Rights) can do this."))

    def _password_notification(self, message, notif_type='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._("Password Policy"),
                'message': message,
                'type': notif_type,
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_force_password_reset(self):
        """Require the selected users to change their password.

        Takes effect on their next request, also in open sessions. Users the
        policy does not apply to (no password, archived, superuser) are skipped,
        and so is the user running the action: locking oneself out in the
        middle of a bulk action helps nobody, and one's own password can be
        changed at any time.
        """
        self._check_password_policy_manager()
        own = self.filtered(lambda user: user.id == self.env.uid)
        users = (self - own).sudo().filtered_domain(self._password_policy_scope_domain())
        users.write({
            'password_reset_required': True,
            'password_reset_requested_by_id': self.env.uid,
            'password_reset_requested_date': fields.Datetime.now(),
        })
        skipped = len(self) - len(own) - len(users)
        message = self.env._("%(count)s user(s) must change their password.", count=len(users))
        if own:
            message += " " + self.env._("Your own account was skipped: change your password yourself.")
        if skipped:
            message += " " + self.env._(
                "%(count)s user(s) skipped (no password, archived or superuser).", count=skipped)
        return self._password_notification(message, 'success' if users else 'warning')

    def action_cancel_password_reset(self):
        self._check_password_policy_manager()
        users = self.sudo().filtered('password_reset_required')
        users.write({
            'password_reset_required': False,
            'password_reset_requested_by_id': False,
            'password_reset_requested_date': False,
        })
        return self._password_notification(self.env._(
            "Required password change cancelled for %(count)s user(s).", count=len(users)))

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------
    @api.model
    def get_password_policy_dashboard(self):
        self._check_password_policy_manager()
        Users = self.sudo().with_context(active_test=True)
        policy = self._get_password_policy()
        complexity = self._get_password_complexity_policy()
        now = fields.Datetime.now()
        scope = self._password_policy_scope_domain()
        counts = {
            state: Users.search_count(self._password_state_domain(state, policy, now))
            for state in ('ok', 'expiring', 'expired', 'reset')
        }
        total = Users.search_count(scope)
        internal = Users.search_count(scope & Domain('share', '=', False))
        compliant = counts['ok'] + counts['expiring']
        return {
            'total': total,
            'internal': internal,
            'portal': total - internal,
            'compliant': compliant,
            'expiring': counts['expiring'],
            'expired': counts['expired'],
            'reset': counts['reset'],
            'never_changed': Users.search_count(scope & Domain('password_last_change', '=', False)),
            'compliance': round(compliant * 100 / total) if total else 100,
            'expiry_enabled': policy['expiry_enabled'],
            'expiry_days': policy['expiry_days'],
            'warning_days': policy['warning_days'][0] if policy['warning_days'] else 0,
            'history_enabled': policy['history_enabled'],
            'history_count': policy['history_count'],
            'complexity_enabled': complexity['enabled'],
            'complexity_min_length': complexity['min_length'],
            'complexity_rules': [label for key, label in (
                ('require_uppercase', 'A-Z'), ('require_lowercase', 'a-z'),
                ('require_number', '0-9'), ('require_special', '@#$'),
            ) if complexity[key]],
        }

    # ------------------------------------------------------------------
    # Reminder emails
    # ------------------------------------------------------------------
    @api.model
    def _cron_password_expiry_reminders(self):
        """Email users whose password expires soon, once per warning step,
        and once more when it has expired."""
        policy = self._get_password_policy()
        if not (policy['expiry_enabled'] and policy['reminder_email']):
            return
        now = fields.Datetime.now()
        warn = policy['warning_days'][0] if policy['warning_days'] else 0
        Users = self.sudo().with_context(active_test=True)
        users = Users.search(
            self._password_policy_scope_domain()
            & Domain('password_reset_required', '=', False)
            & self._password_expired_before_domain(now + timedelta(days=warn), policy))
        reminder = self.env.ref('password_policy_manager.mail_template_password_expiry_reminder',
                                raise_if_not_found=False)
        expired = self.env.ref('password_policy_manager.mail_template_password_expired',
                               raise_if_not_found=False)
        for user in users:
            expiry_date = self._password_expiry_date(user.password_last_change, policy)
            days_left = self._password_days_left(expiry_date, now)
            if days_left <= 0:
                step = 0
            else:
                steps = [days for days in policy['warning_days'] if days_left <= days]
                if not steps:
                    continue
                step = min(steps)
            sent = user.password_reminder_sent
            if sent and sent.isdigit() and int(sent) <= step:
                continue
            template = expired if step == 0 else reminder
            if not template or not user.email:
                continue
            template.with_context(
                password_days_left=max(days_left, 0),
                password_expiry_date=expiry_date,
            ).send_mail(user.id, email_layout_xmlid='mail.mail_notification_light')
            user.password_reminder_sent = str(step)
