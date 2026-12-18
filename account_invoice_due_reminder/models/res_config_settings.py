# -*- coding: utf-8 -*-
# Part of AGBE India. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

PARAM_ENABLED = 'account_invoice_due_reminder.enabled'
PARAM_DAYS = 'account_invoice_due_reminder.days_before'
PARAM_TEMPLATE = 'account_invoice_due_reminder.template_id'
PARAM_ATTACH_PDF = 'account_invoice_due_reminder.attach_pdf'
DEFAULT_DAYS = 3
MAX_DAYS = 90
DEFAULT_TEMPLATE_XMLID = 'account_invoice_due_reminder.mail_template_invoice_due_soon'


def get_due_reminder_config(env):
    """Return the global reminder settings as a dict.

    Reminders are disabled until an administrator turns them on, so that
    installing the module never emails customers by surprise. Invalid values
    fall back to the defaults.
    """
    icp = env['ir.config_parameter'].sudo()
    try:
        days = int(icp.get_param(PARAM_DAYS, DEFAULT_DAYS))
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    if not 1 <= days <= MAX_DAYS:
        days = DEFAULT_DAYS

    template = env['mail.template']
    try:
        template_id = int(icp.get_param(PARAM_TEMPLATE) or 0)
    except (TypeError, ValueError):
        template_id = 0
    if template_id:
        template = env['mail.template'].sudo().browse(template_id).exists()
        if template and template.model != 'account.move':
            template = env['mail.template']
    if not template:
        template = env.ref(DEFAULT_TEMPLATE_XMLID, raise_if_not_found=False) or env['mail.template']

    return {
        'enabled': icp.get_param(PARAM_ENABLED, 'False') == 'True',
        'days': days,
        'template': template.sudo(),
        'attach_pdf': icp.get_param(PARAM_ATTACH_PDF, 'True') != 'False',
    }


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Stored by hand in get_values/set_values: with ``config_parameter=``
    # Odoo deletes the parameter for False, and False is a valid value here.
    due_reminder_enabled = fields.Boolean(string="Due Soon Reminders")
    due_reminder_days = fields.Integer(
        string="Days Before Due Date",
        help="Customers receive the reminder this many days before the "
             "invoice due date.",
    )
    due_reminder_template_id = fields.Many2one(
        'mail.template',
        string="Reminder Email Template",
        domain="[('model', '=', 'account.move')]",
    )
    due_reminder_attach_pdf = fields.Boolean(
        string="Attach Invoice PDF",
        help="Attach the invoice PDF generated when the invoice was sent or "
             "printed. Invoices without a generated PDF are reminded "
             "without attachment.",
    )

    @api.constrains('due_reminder_days')
    def _check_due_reminder_days(self):
        for settings in self:
            if not 1 <= settings.due_reminder_days <= MAX_DAYS:
                raise ValidationError(_(
                    "Days before due date must be between 1 and %(max)s.",
                    max=MAX_DAYS,
                ))

    @api.model
    def get_values(self):
        res = super().get_values()
        config = get_due_reminder_config(self.env)
        res.update(
            due_reminder_enabled=config['enabled'],
            due_reminder_days=config['days'],
            due_reminder_template_id=config['template'].id,
            due_reminder_attach_pdf=config['attach_pdf'],
        )
        return res

    def set_values(self):
        super().set_values()
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param(PARAM_ENABLED, str(bool(self.due_reminder_enabled)))
        icp.set_param(PARAM_DAYS, str(self.due_reminder_days))
        icp.set_param(PARAM_TEMPLATE, str(self.due_reminder_template_id.id or ''))
        icp.set_param(PARAM_ATTACH_PDF, str(bool(self.due_reminder_attach_pdf)))

    def action_open_due_reminder_invoices(self):
        """Open the customer invoices that are inside the reminder window."""
        self.ensure_one()
        return self.env['account.move'].action_open_due_soon_invoices()
