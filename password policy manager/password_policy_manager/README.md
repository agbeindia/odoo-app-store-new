# Password Policy Manager

Password complexity rules, password expiry, expiry reminders, forced password
change, password history and a password security dashboard for Odoo 19
(internal and portal users).

## Features

- **Password complexity** (off by default): minimum length (default 8) and
  uppercase, lowercase, number and special character (each on by default
  once complexity is enabled). Checked on the server for every new password,
  before the history check. Existing passwords keep working.
- **Live checklist**: a progress bar and the rules still missing while typing
  a new password: signup and reset password pages, the backend *Change
  Password* dialogs (own password and administrator wizard), the password
  change page of this module and, with the companion module
  `password_policy_manager_portal` (auto-installed with Portal), the portal
  security page `/my/security`.
- **Password expiry** (off by default): passwords are valid for N days
  (default 90). Enabling expiry starts a new period for every user, so nobody
  is locked out at once. The period runs from the later of the last password
  change and the moment expiry was enabled.
- **Expiry warnings**: on the warning days (default `7,3,1`) the user sees a
  reminder page once per session after login ("Change now" or "Remind me
  later") and gets a reminder email (daily cron). One more email is sent when
  the password has expired. Emails can be switched off.
- **Forced password change**: a user whose password has expired, or whose
  change was required by an administrator, is sent to `/web/password/change`.
  Every other page redirects there and RPC calls fail with "session expired"
  (the web client then reloads onto the change page). This also applies to
  sessions opened before. The user enters the current password and a new
  one; after that they continue where they were going.
- **Password history** (off by default): users cannot reuse their last N
  passwords (default 5, 1 to 24), including the current one. It also applies
  when an administrator sets the password. Only hashes are stored
  (`password.policy.history`, readable by Settings administrators only). They
  are deleted when the feature is off. A password set before the feature was
  enabled is remembered too: at the first change, the current password is
  added to the history before it is replaced.
- **Admin force reset**: the *Force Password Change* / *Cancel Forced Change*
  actions on users (list and form, one or many users), the buttons on the
  *Password Status* list and the *Password Policy* tab of the user form. Odoo
  stores who required the change and when. A password the administrator sets
  for the user keeps the requirement, so "temporary password + forced change"
  works. A password chosen by the user (own change, reset link) ends it.
  The administrator running the action is skipped (no self lock-out).
- **Dashboard**: *Settings > Users & Companies > Password Security*. Shows
  users in scope (internal/portal), compliant, expiring soon, expired, change
  required, never changed and the compliance percentage. Each card opens the
  *Password Status* list with the matching filter.
- **API**: password-based XML-RPC/JSON-RPC logins are refused while the
  password must be changed. API keys keep working.

Users in scope: active internal and portal users with a password, except the
system superuser. Users without a password (OAuth, portal users who have not
signed up yet) show as "Not Applicable".

"Never changed" means no password change was recorded since the module was
installed.

## Installation

1. Add `odoo_apps/password_policy_manager-19.0.1.0.0` to the addons path,
   restart Odoo and click **Apps > Update Apps List**.
2. Install **Password Policy Manager**. It depends on `base_setup`, `mail`
   and `auth_signup`. With Portal installed, **Password Policy Manager -
   Portal** installs itself too (or install it from Apps when Portal was
   already installed).

## Configuration

*Settings > General Settings > Password Policy*:

| Setting | Default | Meaning |
|---|---|---|
| Password Complexity | off | Check new passwords against the rules |
| Minimum length | 8 | Minimum number of characters |
| Uppercase / Lowercase / Number / Special character | on | Required character classes (ASCII) |
| Password Expiry | off | Passwords expire and must be changed |
| Valid for | 90 days | Validity of a password |
| Warn | 7,3,1 | Days before expiry when users are warned (at least one, below the validity) |
| Send Reminder Emails | on | Email on each warning day and once at expiry |
| Password History | off | Refuse recent passwords |
| Remember last | 5 | Number of refused previous passwords (1-24) |

The reminder email templates are *Password Policy: Expiry Reminder* and
*Password Policy: Password Expired* (Settings > Technical > Email Templates).
The cron *Password Policy: Send Expiry Reminders* runs daily.

## Access rights

- Settings: Administration / Settings.
- Dashboard, Password Status, force reset: Administration / Access Rights
  (`base.group_erp_manager`).

## Technical notes

- New fields on `res.users`: `password_last_change`,
  `password_reset_required`, `password_reset_requested_by_id`,
  `password_reset_requested_date`, `password_reminder_sent`. Status fields
  (`password_policy_state`, `password_expiry_date`, `password_days_left`) are
  computed and searchable, not stored.
- The request guard is `ir.http._pre_dispatch`: one small SQL query per
  request of a logged-in browser session. The password pages, logout,
  assets, images and translations stay reachable.
- System parameters: `password_policy_manager.*` (`expiry_start` is the start
  of the expiry period, set at installation and when expiry is enabled).

## Tests

```
./odoo-bin -c odoo.conf --addons-path=addons,odoo_apps/password_policy_manager-19.0.1.0.0 \
    -d <test_db> -i password_policy_manager,portal \
    --test-tags /password_policy_manager,/password_policy_manager_portal \
    --stop-after-init --http-port=8099
```

81 tests with Portal (7 in the portal module): complexity rules on every way of setting a
password, the live checklists (signup, backend dialogs, portal, in headless
Chrome), expiry states and searches, warnings, force reset, RPC refusal,
reminder emails, dashboard counts, settings, password history, the HTTP
change flow (internal and portal users) and the dashboard in the real web
client.

## License

LGPL-3. See `LICENSE`.
