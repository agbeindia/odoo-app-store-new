# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .res_config_settings import get_due_reminder_config

_logger = logging.getLogger(__name__)

REMINDER_PAYMENT_STATES = ('not_paid', 'partial')
CRON_BATCH_SIZE = 50


class AccountMove(models.Model):
    _inherit = 'account.move'

    due_reminder_sent_date = fields.Date(
        string="Due Reminder Sent On",
        copy=False,
        readonly=True,
        help="Last day a due soon reminder was emailed to the customer.",
    )
    due_reminder_due_date = fields.Date(
        string="Reminder For Due Date",
        copy=False,
        readonly=True,
        help="Due date of the invoice when the last reminder was sent. If the "
             "due date is moved later, a new reminder is sent for the new date.",
    )

    # -------------------------------------------------------------------------
    # Domains
    # -------------------------------------------------------------------------

    @api.model
    def _get_due_reminder_base_domain(self):
        """Open customer invoices whose customer has an email address."""
        return [
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('payment_state', 'in', REMINDER_PAYMENT_STATES),
            ('partner_id.email', '!=', False),
        ]

    @api.model
    def _get_due_soon_window_domain(self, today, days):
        return [
            ('invoice_date_due', '>=', today),
            ('invoice_date_due', '<=', today + timedelta(days=days)),
        ]

    @api.model
    def _get_due_reminder_cron_domain(self, today, days):
        """Invoices to remind today.

        An invoice is reminded once per due date: it is skipped when a reminder
        was already sent for a due date that is still today or in the future.
        """
        return (
            self._get_due_reminder_base_domain()
            + self._get_due_soon_window_domain(today, days)
            + ['|', ('due_reminder_due_date', '=', False),
               ('due_reminder_due_date', '<', today)]
        )

    def _is_due_reminder_eligible(self):
        """Python check matching the base domain, for manual sending."""
        self.ensure_one()
        return (
            self.move_type == 'out_invoice'
            and self.state == 'posted'
            and self.payment_state in REMINDER_PAYMENT_STATES
            and bool(self.partner_id.email)
        )

    # -------------------------------------------------------------------------
    # Sending
    # -------------------------------------------------------------------------

    def _send_due_soon_reminder(self, template, attach_pdf=True):
        """Email the reminder to the customer and log it in the chatter."""
        self.ensure_one()
        kwargs = {}
        if attach_pdf and self.invoice_pdf_report_id:
            kwargs['attachment_ids'] = [
                (6, 0, (template.attachment_ids | self.invoice_pdf_report_id).ids)
            ]
        # "View Invoice" instead of the generic "View Journal Entry" button.
        lang = self.partner_id.lang or self.env.lang
        model_description = self.with_context(lang=lang).type_name
        self.with_company(self.company_id).with_context(
            model_description=model_description,
        ).message_post_with_source(
            template,
            message_type='comment',
            subtype_xmlid='mail.mt_comment',
            **kwargs,
        )
        self.write({
            'due_reminder_sent_date': fields.Date.context_today(self),
            'due_reminder_due_date': self.invoice_date_due,
        })

    @api.model
    def _cron_send_due_soon_reminders(self):
        """Scheduled action: remind customers of invoices due soon."""
        config = get_due_reminder_config(self.env)
        if not config['enabled']:
            return
        template = config['template']
        if not template:
            _logger.warning("Invoice due soon reminders: no email template found, nothing sent.")
            return

        today = fields.Date.context_today(self)
        moves = self.search(
            self._get_due_reminder_cron_domain(today, config['days']),
            order='invoice_date_due, id',
        )
        # Invoices payable immediately (due on the invoice date) need no
        # "due soon" warning: the customer just received them.
        moves = moves.filtered(
            lambda m: not m.invoice_date or m.invoice_date < m.invoice_date_due
        )

        cron = self.env['ir.cron']
        remaining = len(moves)
        cron._commit_progress(remaining=remaining)
        sent = failed = 0
        for start in range(0, len(moves), CRON_BATCH_SIZE):
            batch = moves[start:start + CRON_BATCH_SIZE]
            for move in batch:
                try:
                    with self.env.cr.savepoint():
                        move._send_due_soon_reminder(template, config['attach_pdf'])
                    sent += 1
                except Exception:
                    failed += 1
                    _logger.exception(
                        "Invoice due soon reminder failed for %s (id %s)",
                        move.name, move.id,
                    )
            remaining -= len(batch)
            if not cron._commit_progress(len(batch), remaining=remaining):
                # Out of time: the cron runs again and picks up the rest,
                # sent invoices are excluded by the domain.
                break
        if sent or failed:
            _logger.info(
                "Invoice due soon reminders: %s sent, %s failed.", sent, failed,
            )

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------

    def action_send_due_reminder(self):
        """Send the reminder now for the selected invoices.

        Unlike the scheduled action, this ignores the "days before due" window
        and the "already reminded" rule: the user asked for it explicitly.
        """
        config = get_due_reminder_config(self.env)
        template = config['template']
        if not template:
            raise UserError(_(
                "No reminder email template is set. Choose one in "
                "Invoicing > Configuration > Settings > Due Soon Reminders."
            ))

        eligible = self.filtered(lambda m: m._is_due_reminder_eligible())
        if not eligible:
            raise UserError(_(
                "None of the selected documents can be reminded. A reminder "
                "needs a posted customer invoice that is not paid, and a "
                "customer with an email address."
            ))
        for move in eligible:
            move._send_due_soon_reminder(template, config['attach_pdf'])

        skipped = len(self) - len(eligible)
        message = _("%(count)s reminder(s) sent.", count=len(eligible))
        if skipped:
            message += " " + _(
                "%(count)s skipped (not a posted unpaid customer invoice, or "
                "customer without email).", count=skipped,
            )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Due Soon Reminder"),
                'message': message,
                'type': 'warning' if skipped else 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @api.model
    def action_open_due_soon_invoices(self):
        """Open unpaid customer invoices falling due in the reminder window."""
        config = get_due_reminder_config(self.env)
        today = fields.Date.context_today(self)
        action = self.env['ir.actions.act_window']._for_xml_id(
            'account.action_move_out_invoice_type'
        )
        action.update({
            'name': _("Invoices Due in the Next %(days)s Days", days=config['days']),
            'domain': [
                ('move_type', '=', 'out_invoice'),
                ('state', '=', 'posted'),
                ('payment_state', 'in', REMINDER_PAYMENT_STATES),
            ] + self._get_due_soon_window_domain(today, config['days']),
            'context': {'default_move_type': 'out_invoice', 'create': False},
        })
        return action
