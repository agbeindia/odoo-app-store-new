from odoo import api, fields, models
from odoo.exceptions import UserError

from .data_remove import CLEANUP_PLANS, LINK_LABELS


class DataRemoveRecords(models.TransientModel):
    """Confirmation of the "Delete permanently" action of list views:
    deletes the selected documents and their related records (lines, moves,
    payments...) with the cleanup engine of data.remove."""
    _name = 'data.remove.records'
    _description = 'Data Remove: Delete Selected Records'

    res_model = fields.Char(required=True, readonly=True)
    res_ids = fields.Json(required=True, readonly=True)
    summary = fields.Text(readonly=True)
    total = fields.Integer(readonly=True)
    # linked documents options (see the ``links`` of CLEANUP_PLANS)
    link_inventory = fields.Boolean(string=LINK_LABELS['inventory'])
    link_inventory_available = fields.Boolean(readonly=True)
    link_inventory_count = fields.Integer(readonly=True)
    link_account = fields.Boolean(string=LINK_LABELS['account'])
    link_account_available = fields.Boolean(readonly=True)
    link_account_count = fields.Integer(readonly=True)

    def _cleanup_key(self, model_name):
        key = self.env['data.remove']._record_action_models().get(model_name)
        if not key:
            raise UserError(self.env._('Records of "%s" cannot be deleted with Data Remove.', model_name))
        return key

    def _selection(self):
        self.ensure_one()
        plan = CLEANUP_PLANS[self._cleanup_key(self.res_model)]
        return self.env['data.remove']._record_selection(plan, self.res_ids)

    @api.model
    def action_open(self, records):
        """Open the confirmation for deleting ``records`` (called by the
        server action of the list views)."""
        tool = self.env['data.remove']
        tool._ensure_admin()
        if not records:
            raise UserError(self.env._('Select the records to delete first.'))
        plan = CLEANUP_PLANS[self._cleanup_key(records._name)]
        preview = tool._selection_preview(plan, tool._record_selection(plan, records.ids))
        lines = [
            self.env._('%(label)s: %(count)s', label=row['label'], count=row['count'])
            for row in preview['rows']
        ]
        values = {
            'res_model': records._name,
            'res_ids': records.ids,
            'summary': '\n'.join(lines),
            'total': preview['total'],
        }
        for link in preview['links']:
            values[f"link_{link['key']}_available"] = True
            values[f"link_{link['key']}_count"] = link['total']
        wizard = self.create(values)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Delete permanently'),
            'res_model': self._name,
            'res_id': wizard.id,
            'views': [[self.env.ref('data_remove.data_remove_records_view_form').id, 'form']],
            'target': 'new',
        }

    def action_confirm(self):
        self.ensure_one()
        tool = self.env['data.remove'].with_context(data_remove_source='list')
        tool._ensure_admin()
        key = self._cleanup_key(self.res_model)
        selection = self._selection()
        link_keys = [
            link_key for link_key in LINK_LABELS
            if self[f'link_{link_key}'] and self[f'link_{link_key}_available']
        ]
        result = tool._run_selections(
            key, selection, link_keys,
            self.env._('%s selected record(s)', len(selection[self.res_model])),
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': result['title'],
                'message': result['message'] + ' ' + self.env._(
                    'The details are in "Last Result" on the Data Remove dashboard.'
                ),
                'type': result['type'],
                'sticky': result['type'] != 'success',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
