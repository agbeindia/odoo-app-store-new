import logging
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .data_remove import CLEANUP_PLANS

_logger = logging.getLogger(__name__)

INTERVALS = {
    'days': lambda number: relativedelta(days=number),
    'weeks': lambda number: relativedelta(weeks=number),
    'months': lambda number: relativedelta(months=number),
}


class DataRemovePreset(models.Model):
    """A saved cleanup (the cleanup, its filters and options) that can be run
    again in one click, or automatically on a schedule."""
    _name = 'data.remove.preset'
    _description = 'Data Remove: Cleanup Preset'
    _order = 'sequence, name, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    cleanup_key = fields.Selection(selection='_selection_cleanup_key', string='Cleanup', required=True, readonly=True)
    # run_cleanup arguments. A Json field stores an empty dict as NULL, so
    # "filtered without any filter" is told apart from "not filtered" by
    # is_filtered.
    is_filtered = fields.Boolean(readonly=True)
    filters = fields.Json(readonly=True)
    options = fields.Json(readonly=True)
    older_than_days = fields.Integer(
        string='Only older than (days)',
        help="At each run, delete only the documents older than this number of days, "
             "instead of the dates saved with the preset. 0: use the saved dates.",
    )
    summary = fields.Text(compute='_compute_summary')
    details_html = fields.Html(string='What it deletes', compute='_compute_details_html', sanitize=False)
    cleanup_label = fields.Char(compute='_compute_details_html')
    scheduled = fields.Boolean(string='Run automatically')
    interval_number = fields.Integer(string='Every', default=1)
    interval_type = fields.Selection(
        [('days', 'Days'), ('weeks', 'Weeks'), ('months', 'Months')],
        string='Interval', default='weeks', required=True,
    )
    next_run = fields.Datetime(string='Next Run')
    last_run = fields.Datetime(readonly=True)
    last_log_id = fields.Many2one('data.remove.log', string='Last Result', readonly=True, ondelete='set null')
    last_state = fields.Selection(related='last_log_id.state', string='Last Status')
    log_ids = fields.One2many('data.remove.log', 'preset_id', string='History')
    log_count = fields.Integer(compute='_compute_log_count')

    @api.model
    def _selection_cleanup_key(self):
        return [(key, plan['label']) for key, plan in CLEANUP_PLANS.items()] + [
            ('all', self.env._('Delete All Transactional Data')),
        ]

    @api.constrains('interval_number', 'older_than_days')
    def _check_numbers(self):
        for preset in self:
            if preset.interval_number < 1:
                raise ValidationError(self.env._('The schedule interval must be at least 1.'))
            if preset.older_than_days < 0:
                raise ValidationError(self.env._('The number of days cannot be negative.'))

    @api.depends('cleanup_key', 'is_filtered', 'filters', 'options', 'older_than_days')
    def _compute_summary(self):
        tool = self.env['data.remove']
        for preset in self:
            preset.summary = tool._run_summary(
                preset.cleanup_key, preset._effective_filters(relative_label=True), preset.options or {},
            ) if preset.cleanup_key else False

    @api.depends('cleanup_key', 'is_filtered', 'filters', 'options', 'older_than_days')
    def _compute_details_html(self):
        """The rows of the preset card (icon, label, value), as HTML."""
        tool = self.env['data.remove']
        for preset in self:
            plan = CLEANUP_PLANS.get(preset.cleanup_key)
            preset.cleanup_label = plan['label'] if plan else self.env._('Delete All Transactional Data')
            if not preset.cleanup_key:
                preset.details_html = False
                continue
            rows = tool._run_details(
                preset.cleanup_key, preset._effective_filters(relative_label=True), preset.options or {},
            )
            preset.details_html = Markup('<dl class="o_data_remove_details">%s</dl>') % Markup('').join(
                Markup('<div class="o_data_remove_detail"><dt><i class="fa %s"></i>%s</dt><dd>%s</dd></div>') % (
                    escape(row['icon']), escape(row['label']), escape(row['value']),
                )
                for row in rows
            )

    def action_edit_dialog(self):
        """Open the preset in the edit dialog of the dashboard."""
        self.ensure_one()
        self.env['data.remove']._ensure_admin()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Edit Preset'),
            'res_model': self._name,
            'res_id': self.id,
            'views': [[self.env.ref('data_remove.data_remove_preset_view_form_dialog').id, 'form']],
            'target': 'new',
        }

    def _compute_log_count(self):
        counts = dict(self.env['data.remove.log']._read_group(
            [('preset_id', 'in', self.ids)], ['preset_id'], ['__count'],
        ))
        for preset in self:
            preset.log_count = counts.get(preset, 0)

    @api.onchange('scheduled', 'interval_number', 'interval_type')
    def _onchange_schedule(self):
        if self.scheduled and not self.next_run:
            self.next_run = self._next_date(fields.Datetime.now())

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # never turn saved filters into an unfiltered cleanup by mistake
            if vals.get('filters') and 'is_filtered' not in vals:
                vals['is_filtered'] = True
        presets = super().create(vals_list)
        presets._init_next_run()
        return presets

    def write(self, vals):
        res = super().write(vals)
        if 'scheduled' in vals:
            self._init_next_run()
        return res

    def _init_next_run(self):
        for preset in self.filtered(lambda preset: preset.scheduled and not preset.next_run):
            preset.next_run = preset._next_date(fields.Datetime.now())

    def _next_date(self, start):
        self.ensure_one()
        return start + INTERVALS[self.interval_type](max(self.interval_number, 1))

    def _effective_filters(self, relative_label=False):
        """Return the filters of a run now: "older than N days" replaces the
        saved dates. With ``relative_label`` the date is a description."""
        self.ensure_one()
        if not self.is_filtered:
            return None
        filters = dict(self.filters or {})
        if self.older_than_days:
            filters['date_from'] = False
            filters['date_to'] = fields.Date.to_string(
                fields.Date.context_today(self) - timedelta(days=self.older_than_days)
            )
            if relative_label:
                filters['older_than_days'] = self.older_than_days
        return filters

    def _run(self, source):
        """Run the preset, record it and return the summary of the run."""
        self.ensure_one()
        tool = self.env['data.remove'].with_context(data_remove_source=source, data_remove_preset_id=self.id)
        result = tool._execute(self.cleanup_key, self._effective_filters(), self.options or {})
        self.write({'last_run': fields.Datetime.now(), 'last_log_id': result.get('log_id')})
        return result

    def action_run(self):
        self.ensure_one()
        self.env['data.remove']._ensure_admin()
        result = self._run('preset')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': result['title'],
                'message': result['message'],
                'type': result['type'],
                'sticky': result['type'] != 'success',
                # from the dashboard's edit dialog: close it, the dashboard reloads
                'next': {'type': 'ir.actions.act_window_close'} if self.env.context.get('data_remove_dialog')
                else {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_view_logs(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('data_remove.data_remove_log_action')
        action['domain'] = [('preset_id', '=', self.id)]
        return action

    @api.model
    def _cron_run_scheduled(self):
        """Run the scheduled presets that are due (ir.cron)."""
        now = fields.Datetime.now()
        for preset in self.search([('scheduled', '=', True), ('next_run', '<=', now)]):
            try:
                preset._run('schedule')
            except Exception as e:  # noqa: BLE001 - one failing preset must not stop the others
                self.env.cr.rollback()
                _logger.exception('Data Remove: scheduled preset %s failed', preset.name)
                log = self.env['data.remove.log'].sudo().create({
                    'name': preset.name,
                    'source': 'schedule',
                    'preset_id': preset.id,
                    'state': 'failed',
                    'result': str(e),
                })
                preset.write({'last_run': now, 'last_log_id': log.id})
            next_run = preset.next_run or now
            while next_run <= now:
                next_run = preset._next_date(next_run)
            preset.next_run = next_run
            self.env.cr.commit()
