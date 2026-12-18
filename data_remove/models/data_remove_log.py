from odoo import fields, models


class DataRemoveLog(models.Model):
    """Permanent history of the cleanups: who deleted what, when and how."""
    _name = 'data.remove.log'
    _description = 'Data Remove: Cleanup History'
    _order = 'date desc, id desc'

    name = fields.Char(string='Cleanup', required=True, readonly=True)
    date = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now, index=True)
    user_id = fields.Many2one('res.users', string='User', readonly=True, ondelete='set null')
    source = fields.Selection([
        ('dashboard', 'Dashboard'),
        ('list', 'List view selection'),
        ('preset', 'Preset'),
        ('schedule', 'Scheduled preset'),
    ], required=True, readonly=True, default='dashboard')
    preset_id = fields.Many2one('data.remove.preset', readonly=True, ondelete='set null', index='btree_not_null')
    deleted = fields.Integer(string='Deleted Records', readonly=True)
    failed = fields.Integer(string='Failed Tables', readonly=True)
    state = fields.Selection([
        ('success', 'Completed'),
        ('warning', 'Completed with warnings'),
        ('failed', 'Failed'),
    ], string='Status', required=True, readonly=True)
    result = fields.Text(readonly=True)
