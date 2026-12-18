# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from ..models.res_config_settings import (
    PARAM_ATTACH_PDF, PARAM_DAYS, PARAM_ENABLED, PARAM_TEMPLATE,
    get_due_reminder_config,
)


@tagged('post_install', '-at_install')
class TestInvoiceDueReminder(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env['account.move'])
        cls.partner_a.email = 'customer.a@example.com'
        cls.partner_b.email = False
        cls.template = cls.env.ref(
            'account_invoice_due_reminder.mail_template_invoice_due_soon')
        icp = cls.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_ENABLED, 'True')
        icp.set_param(PARAM_DAYS, '3')

    def _invoice(self, due_in, partner=None, invoice_days_ago=10, post=True):
        move = self.init_invoice(
            'out_invoice',
            partner=partner or self.partner_a,
            invoice_date=self.today - timedelta(days=invoice_days_ago),
            amounts=[100.0],
        )
        move.invoice_payment_term_id = False
        move.invoice_date_due = self.today + timedelta(days=due_in)
        if post:
            move.action_post()
        return move

    def _run_cron(self):
        # _commit_progress commits the cursor; not allowed in tests.
        with patch.object(type(self.env['ir.cron']), '_commit_progress',
                          return_value=float('inf')):
            self.env['account.move']._cron_send_due_soon_reminders()

    def _reminder_messages(self, move):
        return move.message_ids.filtered(
            lambda m: m.message_type == 'comment'
            and 'friendly reminder' in (m.body or '')
        )

    # ------------------------------------------------------------------
    # Scheduled action
    # ------------------------------------------------------------------

    def test_cron_sends_reminder_in_window(self):
        move = self._invoice(due_in=2)
        self._run_cron()
        messages = self._reminder_messages(move)
        self.assertEqual(len(messages), 1)
        self.assertIn(self.partner_a, messages.partner_ids)
        self.assertIn(move.name, messages.subject)
        self.assertEqual(move.due_reminder_sent_date, self.today)
        self.assertEqual(move.due_reminder_due_date, move.invoice_date_due)

    def test_cron_window_edges(self):
        due_today = self._invoice(due_in=0)
        last_day = self._invoice(due_in=3)
        too_far = self._invoice(due_in=4)
        overdue = self._invoice(due_in=-1)
        self._run_cron()
        self.assertTrue(due_today.due_reminder_sent_date)
        self.assertTrue(last_day.due_reminder_sent_date)
        self.assertFalse(too_far.due_reminder_sent_date)
        self.assertFalse(overdue.due_reminder_sent_date)

    def test_cron_sends_only_once(self):
        move = self._invoice(due_in=2)
        self._run_cron()
        self._run_cron()
        self.assertEqual(len(self._reminder_messages(move)), 1)

    def test_cron_new_reminder_when_due_date_moved_later(self):
        move = self._invoice(due_in=2)
        self._run_cron()
        # Reminder sent for a past due date, invoice now due again soon.
        move.due_reminder_due_date = self.today - timedelta(days=5)
        self._run_cron()
        self.assertEqual(len(self._reminder_messages(move)), 2)
        self.assertEqual(move.due_reminder_due_date, move.invoice_date_due)

    def test_cron_attaches_existing_invoice_pdf(self):
        with_pdf = self._invoice(due_in=2)
        with_pdf.invoice_pdf_report_file = base64.b64encode(b'%PDF-1.4 test')
        pdf = with_pdf.invoice_pdf_report_id
        self.assertTrue(pdf)
        without_pdf = self._invoice(due_in=2)
        self._run_cron()
        self.assertIn(pdf, self._reminder_messages(with_pdf).attachment_ids)
        self.assertFalse(self._reminder_messages(without_pdf).attachment_ids)

    def test_cron_attach_pdf_disabled(self):
        self.env['ir.config_parameter'].sudo().set_param(PARAM_ATTACH_PDF, 'False')
        move = self._invoice(due_in=2)
        move.invoice_pdf_report_file = base64.b64encode(b'%PDF-1.4 test')
        self._run_cron()
        self.assertFalse(self._reminder_messages(move).attachment_ids)

    def test_cron_disabled_sends_nothing(self):
        self.env['ir.config_parameter'].sudo().set_param(PARAM_ENABLED, 'False')
        move = self._invoice(due_in=2)
        self._run_cron()
        self.assertFalse(move.due_reminder_sent_date)

    def test_cron_skips_ineligible_invoices(self):
        no_email = self._invoice(due_in=2, partner=self.partner_b)
        draft = self._invoice(due_in=2, post=False)
        immediate = self._invoice(due_in=1, invoice_days_ago=-1)  # invoice date == due date
        paid = self._invoice(due_in=2)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=paid.ids,
        ).create({})._create_payments()
        self.assertIn(paid.payment_state, ('paid', 'in_payment'))
        bill = self.init_invoice(
            'in_invoice', partner=self.partner_a,
            invoice_date=self.today - timedelta(days=10), amounts=[100.0],
        )
        bill.invoice_payment_term_id = False
        bill.invoice_date_due = self.today + timedelta(days=2)
        bill.action_post()

        self._run_cron()
        for move in (no_email, draft, immediate, paid, bill):
            self.assertFalse(move.due_reminder_sent_date, move.name)

    def test_cron_partially_paid_invoice_is_reminded(self):
        move = self._invoice(due_in=2)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids,
        ).create({'amount': 30.0})._create_payments()
        self.assertEqual(move.payment_state, 'partial')
        self._run_cron()
        self.assertEqual(move.due_reminder_sent_date, self.today)

    def test_cron_failure_on_one_invoice_does_not_block_others(self):
        first = self._invoice(due_in=1)
        second = self._invoice(due_in=2)
        original = type(self.env['account.move'])._send_due_soon_reminder

        def flaky(move, template, attach_pdf=True):
            if move == first:
                raise ValueError("boom")
            return original(move, template, attach_pdf)

        with patch.object(type(self.env['account.move']), '_send_due_soon_reminder', flaky), \
                self.assertLogs('odoo.addons.account_invoice_due_reminder', level='ERROR'):
            self._run_cron()
        self.assertFalse(first.due_reminder_sent_date)
        self.assertTrue(second.due_reminder_sent_date)

    # ------------------------------------------------------------------
    # Manual action
    # ------------------------------------------------------------------

    def test_manual_action_ignores_window_and_reports_skipped(self):
        far = self._invoice(due_in=30)
        no_email = self._invoice(due_in=2, partner=self.partner_b)
        result = (far | no_email).action_send_due_reminder()
        self.assertEqual(far.due_reminder_sent_date, self.today)
        self.assertFalse(no_email.due_reminder_sent_date)
        self.assertEqual(result['params']['type'], 'warning')
        self.assertIn('1 reminder(s) sent', result['params']['message'])

    def test_manual_action_nothing_eligible(self):
        draft = self._invoice(due_in=2, post=False)
        with self.assertRaises(UserError):
            draft.action_send_due_reminder()

    def test_manual_action_as_invoicing_user(self):
        move = self._invoice(due_in=2)
        user = self.env['res.users'].create({
            'name': 'Billing User',
            'login': 'due_reminder_billing',
            'email': 'billing@example.com',
            'company_id': self.env.company.id,
            'company_ids': [(6, 0, self.env.company.ids)],
            'group_ids': [(6, 0, self.env.ref('account.group_account_invoice').ids)],
        })
        move.with_user(user).action_send_due_reminder()
        self.assertEqual(move.due_reminder_sent_date, self.today)

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def test_settings_roundtrip_and_defaults(self):
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_DAYS, 'abc')
        icp.set_param(PARAM_TEMPLATE, '999999')
        config = get_due_reminder_config(self.env)
        self.assertEqual(config['days'], 3)
        self.assertEqual(config['template'], self.template)

        settings = self.env['res.config.settings'].create({
            'due_reminder_enabled': True,
            'due_reminder_days': 7,
            'due_reminder_template_id': self.template.id,
            'due_reminder_attach_pdf': False,
        })
        settings.set_values()
        config = get_due_reminder_config(self.env)
        self.assertTrue(config['enabled'])
        self.assertEqual(config['days'], 7)
        self.assertFalse(config['attach_pdf'])

        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'due_reminder_days': 0})

    def test_disabled_by_default(self):
        self.env['ir.config_parameter'].sudo().search(
            [('key', '=', PARAM_ENABLED)]).unlink()
        self.assertFalse(get_due_reminder_config(self.env)['enabled'])

    def test_open_due_soon_invoices_action(self):
        inside = self._invoice(due_in=2)
        outside = self._invoice(due_in=10)
        action = self.env['account.move'].action_open_due_soon_invoices()
        found = self.env['account.move'].search(action['domain'])
        self.assertIn(inside, found)
        self.assertNotIn(outside, found)
