import logging
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command, Domain
from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo.tools import SQL, format_date, mute_logger
from odoo.tools.safe_eval import datetime as safe_datetime, safe_eval, time as safe_time
from odoo.tools.sql import column_exists, table_exists

_logger = logging.getLogger(__name__)

# What each cleanup button wipes.
#
# ``models`` are emptied in the listed order (children before parents). An
# entry is a model name, or ``(model name, SQL condition)`` to delete only the
# matching rows. Rows still used by records that are kept (a restricting
# foreign key) are kept as well and reported, the rest is deleted.
#
# ``group``, ``icon`` (Font Awesome) and ``description`` place the cleanup on
# the dashboard; ``count_models`` are the models whose record count its card
# shows (all of ``models`` by default).
#
# ``filter`` lets the dashboard delete only some documents: those of
# ``model`` matching a date range on ``date_field`` (None: no date filter),
# companies (on ``company_field``, ``only_companies``: not shared with other
# companies), states of ``state_field``, the values of the ``choices``
# selection/many2one fields, active or archived (``active_filter``) and the
# fixed ``domain``, together with the ``related`` records ``(model, [paths to
# the document])`` or ``(model, {'company': path})`` (the records of the
# chosen companies). ``list_action``: False for no "Delete permanently"
# action in the list view of the documents. The filters of the list view
# (search view) of ``model`` are offered too, unless ``search_filters`` is
# False, followed by the ``extra_filters``: groups of ``(name, label, method)``
# whose method returns the domain (None when it does not apply). ``choices``
# entries are field names or ``(field path, label)``. The other models of the
# cleanup are not touched by a filtered cleanup and no sequence restarts.
# ``links`` ``{cleanup key: [paths to the document]}`` are documents of other
# cleanups (e.g. the deliveries of sales orders) that can be deleted with
# the filtered documents; the paths start from the filtered model of that
# other cleanup.
#
# ``dependent_lines`` ``{model: column}`` are records that cannot exist
# without the record of their column: only those of the records actually
# deleted are deleted. ``optional_models`` are only deleted when chosen (never
# by default, never because another model requires them).
#
# ``keep_xmlids`` are records that are never deleted and ``keep_module_data``
# models whose records created by an installed app (not by users) are kept.
#
# ``sequences`` are ir.sequence codes restarted at 1 afterwards and
# ``sequence_fields`` are ``(model, field, domain)`` many2one fields to
# ir.sequence whose sequences are restarted too.
#
# Models that are not installed are skipped, so one list covers every
# combination of installed apps. Everything applies to all companies.
CLEANUP_PLANS = {
    'sales': {
        'label': 'Sales',
        'icon': 'fa-line-chart',
        'description': 'Quotations and sales orders',
        'models': ['sale.order.line', 'sale.order'],
        'sequences': ['sale.order'],
        'filter': {
            'model': 'sale.order', 'date_field': 'date_order', 'state_field': 'state',
            'related': [('sale.order.line', ['order_id'])],
            'links': {
                'inventory': ['sale_id'],
                'account': ['line_ids.sale_line_ids.order_id'],
            },
        },
    },
    'product': {
        'label': 'Products',
        'icon': 'fa-cube',
        'description': 'Products and their variants',
        'models': [
            'sale.order.template.line', 'product.combo.item', 'delivery.carrier',
            'product.product', 'product.template',
        ],
        'count_models': ['product.template', 'product.product'],
        # configuration lines that cannot exist without their product: only
        # those of the products actually deleted go with them
        'dependent_lines': {
            'sale.order.template.line': 'product_id',
            'product.combo.item': 'product_id',
            'delivery.carrier': 'product_id',
        },
        # a delivery method is a whole setup (prices, carrier account...):
        # only deleted when chosen, never required
        'optional_models': ['delivery.carrier'],
        # technical products that installed apps look up by XML id
        'keep_xmlids': [
            'appointment_account_payment.default_booking_product',
            'event_product.product_product_event',
            'hr_expense.product_product_no_cost',
            'loyalty.ewallet_product_50',
            'loyalty.gift_card_product_50',
            'partner_commission.product_commission',
            'point_of_sale.product_product_tip',
            'pos_discount.product_product_consumable',
            'pos_sale.default_downpayment_product',
            'pos_settle_due.product_product_deposit',
            'pos_settle_due.product_product_settle',
            'pos_settle_due.product_product_settle_invoice',
            'pos_tyro.product_product_tyro_surcharge',
            'pos_urban_piper.product_delivery_charges',
            'pos_urban_piper.product_other_charges',
            'pos_urban_piper.product_packaging_charges',
            'sale_amazon.default_product',
            'sale_amazon.shipping_product',
            'sale_lazada.default_sale_product',
            'sale_shopee.default_sale_product',
            'sale_timesheet.time_product',
        ],
        'filter': {
            'model': 'product.template', 'date_field': 'create_date',
            'choices': ['categ_id', 'uom_id'],
            'extra_filters': [
                [('dr_unused', 'Never used', '_domain_product_unused'),
                 ('dr_used', 'Used in documents', '_domain_product_used')],
                [('dr_with_vendors', 'With vendors', '_domain_product_with_vendors')],
            ],
            'related': [
                ('sale.order.template.line', ['product_id.product_tmpl_id']),
                ('product.combo.item', ['product_id.product_tmpl_id']),
                ('delivery.carrier', ['product_id.product_tmpl_id']),
                ('product.product', ['product_tmpl_id']),
            ],
            'note': 'Products still used by documents you keep, and the technical products of the apps, are kept. '
                    'Quotation template lines and combo items of the deleted products go with them; '
                    'delivery methods only when you check them.',
        },
    },
    'product_attribute': {
        'label': 'Product Attributes',
        'icon': 'fa-tags',
        'description': 'Attributes and their values',
        'models': ['product.attribute.value', 'product.attribute'],
        'filter': {
            'model': 'product.attribute', 'date_field': 'create_date',
            'choices': ['display_type', 'create_variant'],
            'extra_filters': [
                [('dr_unused', 'Not used by any product', '_domain_attribute_unused'),
                 ('dr_used', 'Used by products', '_domain_attribute_used')],
            ],
            'related': [('product.attribute.value', ['attribute_id'])],
            'note': 'Attributes still used by products are kept.',
        },
    },
    'pos': {
        'label': 'POS',
        'icon': 'fa-desktop',
        'description': 'POS orders, payments and sessions',
        'count_models': ['pos.order', 'pos.order.line', 'pos.payment', 'pos.session'],
        'models': ['pos.payment', 'pos.order.line', 'pos.order', 'pos.session'],
        'sequences': ['pos.session', 'pos.order.line'],
        'sequence_fields': [
            ('pos.config', 'order_seq_id', []),
            ('pos.config', 'order_backend_seq_id', []),
            ('pos.config', 'order_line_seq_id', []),
        ],
        'filter': {
            'model': 'pos.order', 'date_field': 'date_order', 'state_field': 'state',
            'related': [('pos.order.line', ['order_id']), ('pos.payment', ['pos_order_id'])],
            'links': {
                'inventory': ['pos_order_id'],
                'account': ['pos_order_ids'],
            },
            'note': 'POS sessions are not deleted by a filtered cleanup.',
        },
    },
    'purchase': {
        'label': 'Purchase',
        'icon': 'fa-shopping-cart',
        'description': 'RFQs, purchase orders and agreements',
        'count_models': ['purchase.order', 'purchase.order.line', 'purchase.requisition'],
        'models': [
            'purchase.order.line', 'purchase.order',
            'purchase.requisition.line', 'purchase.requisition',
        ],
        'sequences': [
            'purchase.order',
            'purchase.requisition.blanket.order',
            'purchase.requisition.purchase.template',
        ],
        'filter': {
            'model': 'purchase.order', 'date_field': 'date_order', 'state_field': 'state',
            'related': [('purchase.order.line', ['order_id'])],
            'links': {
                'inventory': ['move_ids.purchase_line_id.order_id'],
                'account': ['line_ids.purchase_line_id.order_id'],
            },
            'note': 'Purchase agreements are not deleted by a filtered cleanup.',
        },
    },
    'expense': {
        'label': 'Expenses',
        'icon': 'fa-money',
        'description': 'Employee expenses',
        'models': ['hr.expense'],
        'sequences': ['hr.expense.invoice'],
        'filter': {
            'model': 'hr.expense', 'date_field': 'date', 'state_field': 'state',
            'links': {'account': ['expense_ids', 'line_ids.expense_id']},
        },
    },
    'payroll': {
        'label': 'Payroll',
        'icon': 'fa-id-card-o',
        'description': 'Payslips and payslip batches',
        'models': ['hr.payslip', 'hr.payslip.run'],
        'sequences': ['salary.slip'],
        'filter': {
            'model': 'hr.payslip', 'date_field': 'date_to', 'state_field': 'state',
            'note': 'Payslip batches are not deleted by a filtered cleanup.',
        },
    },
    'mrp': {
        'label': 'Manufacturing Orders',
        'icon': 'fa-industry',
        'description': 'Manufacturing, work and unbuild orders',
        'count_models': ['mrp.production', 'mrp.workorder', 'mrp.unbuild'],
        'models': [
            'mrp.workcenter.productivity', 'mrp.workorder',
            'mrp.unbuild', 'mrp.production',
        ],
        'sequences': ['mrp.unbuild'],
        # manufacturing order names come from the operation type sequence
        'sequence_fields': [
            ('stock.picking.type', 'sequence_id', [('code', '=', 'mrp_operation')]),
        ],
        'filter': {
            'model': 'mrp.production', 'date_field': 'date_start', 'state_field': 'state',
            'related': [
                ('mrp.workcenter.productivity', ['workorder_id.production_id']),
                ('mrp.workorder', ['production_id']),
            ],
            'note': 'Unbuild orders are not deleted by a filtered cleanup.',
        },
    },
    'mrp_bom': {
        'label': 'Bills of Materials',
        'icon': 'fa-sitemap',
        'description': 'Bills of materials and their components',
        'count_models': ['mrp.bom', 'mrp.bom.line'],
        'models': ['mrp.bom.line', 'mrp.bom'],
        'filter': {
            'model': 'mrp.bom', 'date_field': 'create_date',
            'choices': [('product_tmpl_id.categ_id', 'Product Category'), 'picking_type_id'],
            'extra_filters': [
                [('dr_unused', 'Never used in a manufacturing order', '_domain_bom_unused'),
                 ('dr_used', 'Used in manufacturing orders', '_domain_bom_used')],
                [('dr_archived_product', 'BoM of an archived product', '_domain_bom_archived_product')],
            ],
            'related': [('mrp.bom.line', ['bom_id'])],
        },
    },
    'inventory': {
        'label': 'Inventory',
        'icon': 'fa-cubes',
        'description': 'Transfers, moves, quants, lots and packages',
        'count_models': ['stock.picking', 'stock.move', 'stock.quant', 'stock.lot', 'stock.package', 'product.value'],
        'models': [
            'stock.move.line', 'stock.quant', 'product.value', 'stock.scrap',
            'stock.move', 'stock.picking', 'stock.picking.batch',
            'stock.package', 'stock.lot', 'stock.reference',
        ],
        'sequences': [
            'stock.picking', 'stock.scrap', 'stock.package', 'stock.lot.serial',
            'picking.batch', 'picking.wave',
        ],
        'sequence_fields': [
            ('stock.picking.type', 'sequence_id',
             [('code', 'in', ['incoming', 'outgoing', 'internal', 'dropship'])]),
        ],
        'filter': {
            'model': 'stock.picking', 'date_field': 'scheduled_date', 'state_field': 'state',
            'related': [
                ('stock.move.line', ['picking_id', 'move_id.picking_id']),
                ('product.value', ['move_id.picking_id']),
                ('stock.move', ['picking_id']),
            ],
            'note': 'Only transfers and their moves are deleted: on hand quantities, lots and packages are not changed.',
        },
    },
    'account': {
        'label': 'Accounting Entries',
        'icon': 'fa-book',
        'description': 'Invoices, bills, entries and payments',
        'count_models': ['account.move', 'account.move.line', 'account.payment', 'account.bank.statement.line', 'account.analytic.line'],
        # Journal entry numbers are not ir.sequence based: they restart on
        # their own once the entries are gone. Only payments use a sequence.
        'models': [
            'payment.transaction', 'account.bank.statement.line',
            'account.payment', 'account.analytic.line',
            'account.analytic.account', 'account.partial.reconcile',
            'account.move.line', 'account.move',
        ],
        'sequences': ['account.payment'],
        'filter': {
            'model': 'account.move', 'date_field': 'date', 'state_field': 'state',
            'related': [
                ('account.bank.statement.line', ['move_id']),
                ('account.payment', ['move_id']),
                ('account.analytic.line', ['move_line_id.move_id']),
                ('account.partial.reconcile', ['debit_move_id.move_id', 'credit_move_id.move_id']),
                ('account.move.line', ['move_id']),
            ],
            'note': 'Entries reconciled with deleted entries become unreconciled. Analytic accounts are kept.',
        },
    },
    'account_chart': {
        'label': 'Chart of Accounts',
        'icon': 'fa-university',
        'description': 'Accounts, taxes, journals and fiscal positions',
        'count_models': ['account.account', 'account.tax', 'account.journal', 'account.fiscal.position'],
        # the models a chart template installs (see TEMPLATE_MODELS of the
        # account module), children first
        'models': [
            'account.bank.statement', 'account.reconcile.model',
            'account.fiscal.position', 'account.tax', 'account.tax.group',
            'account.journal',
            # payment methods of the journals deleted above (the database only
            # empties their journal) still point at the outstanding accounts
            ('account.payment.method.line', SQL('account_payment_method_line.journal_id IS NULL')),
            'account.account', 'account.group',
        ],
        # by company: the accounts of the chosen companies only (not those shared
        # with another company) and everything else of these companies
        'filter': {
            'model': 'account.account', 'date_field': None,
            'company_field': 'company_ids', 'only_companies': True, 'search_filters': False,
            'choices': ['account_type'],
            'extra_filters': [
                [('dr_without_entries', 'Accounts without entries', '_domain_account_without_entries'),
                 ('dr_with_entries', 'Accounts with entries', '_domain_account_with_entries')],
            ],
            'related': [
                ('account.bank.statement', {'company': 'company_id'}),
                ('account.reconcile.model', {'company': 'company_id'}),
                ('account.fiscal.position', {'company': 'company_id'}),
                ('account.tax', {'company': 'company_id'}),
                ('account.tax.group', {'company': 'company_id'}),
                ('account.journal', {'company': 'company_id'}),
                ('account.payment.method.line', {'company': 'journal_id.company_id'}),
                ('account.group', {'company': 'company_id'}),
            ],
            'list_action': False,
            'note': 'With only companies chosen, their whole chart of accounts is deleted (accounts, taxes, journals, fiscal positions...). '
                    'With other filters, only the matching accounts are deleted. Accounts shared with other companies are kept.',
        },
    },
    'project': {
        'label': 'Project',
        'icon': 'fa-tasks',
        'description': 'Projects, tasks, milestones and updates',
        'count_models': ['project.project', 'project.task', 'project.milestone', 'project.update'],
        'models': [
            'project.update', 'project.task', 'project.task.recurrence',
            'project.milestone', 'project.project',
        ],
        'filter': {
            'model': 'project.task', 'date_field': 'create_date', 'state_field': 'state',
            'note': 'Only tasks are deleted by a filtered cleanup: projects, milestones and updates are kept.',
        },
    },
    'quality': {
        'label': 'Quality',
        'icon': 'fa-check-square-o',
        'description': 'Quality checks and alerts',
        'models': ['quality.check', 'quality.alert'],
        'sequences': ['quality.check', 'quality.alert'],
        'filter': {'model': 'quality.check', 'date_field': 'control_date', 'state_field': 'quality_state'},
    },
    'quality_setting': {
        'label': 'Quality Settings',
        'icon': 'fa-sliders',
        'description': 'Control points, teams, stages and tags',
        'count_models': ['quality.point', 'quality.alert.team', 'quality.alert.stage', 'quality.point.test_type'],
        'models': [
            'quality.point', 'quality.alert.stage', 'quality.alert.team',
            'quality.point.test_type', 'quality.reason', 'quality.tag',
        ],
        'sequences': ['quality.point'],
        # test types are installed by the apps (instructions, register
        # production, ...) and looked up by them, only custom ones go
        'keep_module_data': ['quality.point.test_type'],
        'filter': {
            'model': 'quality.point', 'date_field': 'create_date',
            'choices': ['team_id', 'test_type_id', 'picking_type_ids', 'product_category_ids'],
            'extra_filters': [
                [('dr_without_checks', 'Without quality checks', '_domain_point_without_checks'),
                 ('dr_with_checks', 'With quality checks', '_domain_point_with_checks')],
            ],
            'note': 'Only control points are deleted by a filtered cleanup: teams, stages, test types, reasons and tags are kept.',
        },
    },
    'website': {
        'label': 'Website and Blog',
        'icon': 'fa-globe',
        'description': 'Blogs, posts, wishlists, visitors and redirects',
        'count_models': ['blog.post', 'blog.blog', 'product.wishlist', 'website.visitor', 'website.rewrite'],
        'models': [
            'blog.post', 'blog.tag', 'blog.tag.category', 'blog.blog',
            'product.wishlist', 'website.visitor', 'website.rewrite',
        ],
    },
    'message': {
        'label': 'Chatter Messages',
        'icon': 'fa-comments-o',
        'description': 'Chatter messages, followers and activities',
        'models': [
            ('mail.message', SQL("mail_message.model IS DISTINCT FROM 'discuss.channel'")),
            'mail.followers', 'mail.activity',
        ],
        'filter': {
            'model': 'mail.message', 'date_field': 'date', 'search_filters': False,
            'domain': ['|', ('model', '=', False), ('model', '!=', 'discuss.channel')],
            'note': 'Only messages are deleted by a filtered cleanup: followers and activities are kept.',
        },
    },
    'discuss': {
        'label': 'Discuss Messages',
        'icon': 'fa-comment-o',
        'description': 'Messages of Discuss channels and chats',
        'models': [('mail.message', SQL("mail_message.model = 'discuss.channel'"))],
        'filter': {
            'model': 'mail.message', 'date_field': 'date', 'search_filters': False,
            'domain': [('model', '=', 'discuss.channel')],
        },
    },
}

# Order used by "Delete All Transactional Data".
# NOTE: product, product_attribute and mrp_bom are intentionally excluded —
# they are considered master data, not transactional data. Discuss messages
# are conversations between users, not test data, so they are excluded too.
REMOVE_ALL_ORDER = [
    'account', 'quality', 'website', 'quality_setting', 'inventory',
    'purchase', 'mrp', 'sales', 'project', 'pos', 'expense', 'payroll',
    'account_chart', 'message',
]

# Sections of the dashboard and the order of their cards.
DASHBOARD_GROUPS = [
    ('transactional', [
        'sales', 'purchase', 'inventory', 'mrp', 'account', 'pos',
        'project', 'expense', 'payroll', 'quality', 'website',
    ]),
    ('master', ['product', 'product_attribute', 'mrp_bom', 'account_chart', 'quality_setting']),
    ('communication', ['message', 'discuss']),
]

# Tables that point at any record through a (model, res_id) pair. Their rows
# are not removed by the database when that record is deleted with SQL.
ORPHAN_TABLES = [
    ('mail.message', 'model'),
    ('mail.activity', 'res_model'),
    ('mail.followers', 'res_model'),
    ('rating.rating', 'res_model'),
    ('ir.attachment', 'res_model'),
    ('ir.model.data', 'model'),
]

# What the "linked documents" options of a filtered cleanup delete.
LINK_LABELS = {
    'inventory': 'Linked transfers (deliveries, receipts) and their stock moves',
    'account': 'Linked invoices, bills and journal entries',
}
LINK_SHORT_LABELS = {
    'inventory': 'Transfers',
    'account': 'Invoices and entries',
}



class DataRemove(models.TransientModel):
    _name = 'data.remove'
    _description = 'Data Remove'

    # No records are created: the dashboard (static/src/dashboard) calls the
    # public methods at the end of this class. Every run is recorded in
    # data.remove.log; the context keys ``data_remove_source`` and
    # ``data_remove_preset_id`` say where it comes from.

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _ensure_admin(self):
        """Raise AccessError if the current user is not a system administrator."""
        if not (self.env.su or self.env.user.has_group('base.group_system')):
            raise AccessError(
                self.env._('Only administrators can use the Data Remove tool.')
            )

    def _table_model(self, model_name):
        """Return the registry class of ``model_name`` if it has a real table."""
        model = self.env.registry.get(model_name)
        if model is None or model._abstract or not model._auto:
            return None
        return model

    def _describe_table(self, table, label=None):
        """Name a table, with the cleanup that empties it when it is another
        one than the cleanup ``label`` being run."""
        for plan in CLEANUP_PLANS.values():
            for entry in plan['models']:
                model = self._table_model(entry if isinstance(entry, str) else entry[0])
                if model is not None and model._table == table:
                    if plan['label'] == label:
                        return table
                    return self.env._('%(table)s (run "%(plan)s" first)', table=table, plan=plan['label'])
        return table

    def _failure_reason(self, error, label=None):
        """Short, user readable explanation of a failed DELETE."""
        message = getattr(getattr(error, 'diag', None), 'message_primary', None) or str(error)
        if getattr(error, 'pgcode', None) == '23503':  # foreign_key_violation
            match = re.search(r'on table \"([^\"]+)\"\s*$', message)
            if match:
                return self.env._('still used by records in table %s', self._describe_table(match.group(1), label))
        return message.strip().splitlines()[0] if message.strip() else repr(error)

    def _set_null_blocker(self, error):
        """Return the ``(table, column)`` of the "on delete set null" foreign
        key behind ``error`` when emptying that column broke a NOT NULL or
        CHECK constraint of the referencing table, else None."""
        if getattr(error, 'pgcode', None) not in ('23502', '23514'):  # not_null / check violation
            return None
        context = getattr(getattr(error, 'diag', None), 'context', None) or ''
        match = re.search(r'UPDATE ONLY "[^"]+"\."([^"]+)" SET "([^"]+)" = NULL', context)
        return (match.group(1), match.group(2)) if match else None

    def _blocking_foreign_keys(self, table, emptied_tables):
        """Return ``(table, column)`` of the foreign keys that stop a row of
        ``table`` from being deleted while they still point at it: restricting
        keys, and cascading keys of ``emptied_tables``, the tables emptied
        earlier by the same cleanup or left out of it (their remaining rows
        are kept on purpose and must not be cascaded)."""
        self.env.cr.execute(SQL(
            """
            SELECT child.relname, att.attname, con.confdeltype
              FROM pg_constraint con
              JOIN pg_class child ON child.oid = con.conrelid
              JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1]
             WHERE con.contype = 'f'
               AND con.confrelid = %s::regclass
               AND con.conrelid != con.confrelid
               AND array_length(con.conkey, 1) = 1
            """,
            table,
        ))
        return [
            (child, column) for child, column, action in self.env.cr.fetchall()
            if action in ('r', 'a') or (action == 'c' and child in emptied_tables)
        ]

    def _wipe_model(self, model_name, report, where=None, keep_ids=(), emptied_tables=(), label=None):
        """Delete the rows of ``model_name`` with plain SQL.

        Only the rows matching ``where`` are deleted, except ``keep_ids`` and
        the rows still used by a record that is kept. Each table is committed
        on its own so one failing table does not undo the others. The outcome
        is appended to ``report`` as ``(status, model_name, detail)``.
        """
        model = self._table_model(model_name)
        if model is None:
            report.append(('skipped', model_name, None))
            return
        table = model._table
        cr = self.env.cr
        scope = [where] if where else []
        blockers = None
        while True:
            try:
                if blockers is None:
                    blockers = self._blocking_foreign_keys(table, emptied_tables)
                conditions = list(scope)
                if keep_ids:
                    conditions.append(SQL('%s NOT IN %s', SQL.identifier(table, 'id'), tuple(keep_ids)))
                conditions += [
                    SQL(
                        'NOT EXISTS (SELECT 1 FROM %s WHERE %s = %s)',
                        SQL.identifier(child), SQL.identifier(child, column), SQL.identifier(table, 'id'),
                    )
                    for child, column in blockers
                ]
                # failures are reported below, not as a server error
                with mute_logger('odoo.sql_db'):
                    cr.execute(SQL(
                        'DELETE FROM %s%s', SQL.identifier(table),
                        SQL(' WHERE %s', SQL(' AND ').join(conditions)) if conditions else SQL(),
                    ))
                deleted = cr.rowcount
                if deleted:
                    self._purge_references(model_name, table)
                kept = self._kept_detail(table, scope, keep_ids, blockers)
                cr.commit()
                break
            except Exception as e:
                # an aborted transaction would make every following DELETE fail
                cr.rollback()
                # an optional link that must stay set (e.g. a product on a
                # quotation template line): keep the records it points at
                blocker = self._set_null_blocker(e)
                if blocker and blocker not in blockers:
                    blockers.append(blocker)
                    continue
                _logger.warning('Data Remove: cannot empty %s: %s', model_name, e)
                report.append(('failed', model_name, self._failure_reason(e, label)))
                return
        report.append(('deleted', model_name, deleted))
        if kept:
            report.append(('kept', model_name, kept))

    def _kept_detail(self, table, scope, keep_ids, blockers):
        """Return ``(count, protected, [table, ...])`` describing the rows of
        ``table`` within ``scope`` that were not deleted, or None."""
        cr = self.env.cr
        where = SQL(' WHERE %s', SQL(' AND ').join(scope)) if scope else SQL()
        cr.execute(SQL('SELECT COUNT(*) FROM %s%s', SQL.identifier(table), where))
        count = cr.fetchone()[0]
        if not count:
            return None
        protected = 0
        if keep_ids:
            cr.execute(SQL('SELECT COUNT(*) FROM %s WHERE id IN %s', SQL.identifier(table), tuple(keep_ids)))
            protected = cr.fetchone()[0]
        used_by = []
        for child, column in blockers:
            cr.execute(SQL(
                'SELECT 1 FROM %s JOIN %s ON %s = %s%s LIMIT 1',
                SQL.identifier(child), SQL.identifier(table),
                SQL.identifier(child, column), SQL.identifier(table, 'id'),
                where,
            ))
            if cr.fetchone() and child not in used_by:
                used_by.append(child)
        return count, protected, used_by

    def _purge_references(self, model_name, table):
        """Remove references to deleted ``model_name`` records that the
        database cannot clean up itself: company dependent fields (stored as
        jsonb, one value per company) and default values (ir.default)."""
        cr = self.env.cr
        exists = SQL('EXISTS (SELECT 1 FROM %s x WHERE x.id = (e.value #>> %s)::int)', SQL.identifier(table), '{}')
        for other in self.env.registry.values():
            if other._abstract or not other._auto:
                continue
            for field in other._fields.values():
                if not (field.type == 'many2one' and field.comodel_name == model_name
                        and field.company_dependent and field.store
                        and column_exists(cr, other._table, field.name)):
                    continue
                column = SQL.identifier(other._table, field.name)
                cr.execute(SQL(
                    """
                    UPDATE %(table)s
                       SET %(name)s = (SELECT jsonb_object_agg(e.key, e.value)
                                         FROM jsonb_each(%(column)s) e
                                        WHERE jsonb_typeof(e.value) != 'number' OR %(exists)s)
                     WHERE jsonb_typeof(%(column)s) = 'object'
                       AND EXISTS (SELECT 1 FROM jsonb_each(%(column)s) e
                                    WHERE jsonb_typeof(e.value) = 'number' AND NOT %(exists)s)
                    """,
                    table=SQL.identifier(other._table), name=SQL.identifier(field.name),
                    column=column, exists=exists,
                ))
        # many2one defaults hold one id, many2many defaults a JSON list of ids
        cr.execute(SQL(
            """
            DELETE FROM ir_default d
             USING ir_model_fields f
             WHERE d.field_id = f.id AND f.relation = %s AND f.ttype = 'many2one'
               AND d.json_value ~ '^[0-9]+$'
               AND NOT EXISTS (SELECT 1 FROM %s x WHERE x.id = d.json_value::int)
            """,
            model_name, SQL.identifier(table),
        ))
        cr.execute(SQL(
            """
            UPDATE ir_default d
               SET json_value = (SELECT COALESCE(jsonb_agg(e.value), '[]'::jsonb)::text
                                   FROM jsonb_array_elements(d.json_value::jsonb) e
                                  WHERE %(exists)s)
              FROM ir_model_fields f
             WHERE d.field_id = f.id AND f.relation = %(model)s AND f.ttype = 'many2many'
               AND jsonb_typeof(d.json_value::jsonb) = 'array'
            """,
            model=model_name, exists=exists,
        ))

    def _restart_sequences(self, plan):
        """Restart the sequences of ``plan`` at 1, including their date
        ranges. Returns how many sequences were restarted."""
        sequences = self.env['ir.sequence'].sudo().with_context(active_test=False)
        try:
            found = sequences.search([('code', 'in', plan.get('sequences', []))]) if plan.get('sequences') else sequences
            for model_name, field_name, domain in plan.get('sequence_fields', []):
                if model_name in self.env and field_name in self.env[model_name]._fields:
                    records = self.env[model_name].sudo().with_context(active_test=False).search(domain)
                    found |= records.mapped(field_name)
            if found:
                found.write({'number_next': 1})
                found.date_range_ids.write({'number_next': 1})
            return len(found)
        except Exception as e:
            self.env.cr.rollback()
            _logger.warning('Data Remove: cannot restart sequences of %s: %s', plan['label'], e)
            return 0

    def _kept_ids(self, plan, model_name):
        """Return the ids of ``model_name`` records ``plan`` must not delete."""
        ids = set()
        if model_name in plan.get('keep_module_data', []):
            self.env.cr.execute(SQL(
                "SELECT res_id FROM ir_model_data WHERE model = %s AND module NOT LIKE %s",
                model_name, '\\_\\_%',
            ))
            ids.update(res_id for (res_id,) in self.env.cr.fetchall())
        for xmlid in plan.get('keep_xmlids', []):
            record = self.env.ref(xmlid, raise_if_not_found=False)
            if not record:
                continue
            if record._name == model_name:
                ids.add(record.id)
            elif record._name == 'product.template' and model_name == 'product.product':
                ids.update(record.with_context(active_test=False).product_variant_ids.ids)
            elif record._name == 'product.product' and model_name == 'product.template':
                ids.add(record.product_tmpl_id.id)
        return ids

    def _run_plan(self, key, report, selection=None, only_models=None, conditions=None):
        """Run the cleanup ``key``. With a ``selection`` ``{model: ids}`` (a
        filtered cleanup) only those records are deleted and no sequence is
        restarted, as the other documents are still there. With
        ``only_models`` the other models of the cleanup are kept, and so are
        the records of the selected models that would cascade on them.
        ``conditions`` ``{model: SQL}`` restrict the deleted records of some
        models (see _required_conditions)."""
        plan = CLEANUP_PLANS[key]
        conditions = conditions or {}
        emptied_tables = set()
        skipped_models = set()
        if selection is not None:
            # the models of the cleanup left out of the selection (not part of
            # a filtered cleanup, or unchecked) are kept: the documents whose
            # records of these models would be deleted by a cascade are kept too
            for entry in plan['models']:
                model_name = entry if isinstance(entry, str) else entry[0]
                model = self._table_model(model_name)
                if model_name not in selection and model is not None:
                    emptied_tables.add(model._table)
        if only_models is not None:
            for entry in plan['models']:
                model_name = entry if isinstance(entry, str) else entry[0]
                model = self._table_model(model_name)
                if model_name not in only_models and model is not None:
                    skipped_models.add(model_name)
                    emptied_tables.add(model._table)
        for entry in plan['models']:
            model_name, where = (entry, None) if isinstance(entry, str) else entry
            if model_name in skipped_models:
                continue
            if selection is not None:
                if model_name not in selection:
                    continue
                model = self._table_model(model_name)
                if not selection[model_name]:
                    report.append(('deleted', model_name, 0))
                    emptied_tables.add(model._table)
                    continue
                where = SQL('%s IN %s', SQL.identifier(model._table, 'id'), tuple(selection[model_name]))
            if model_name in conditions:
                where = SQL('%s AND %s', where, conditions[model_name]) if where else conditions[model_name]
            self._wipe_model(
                model_name, report, where=where,
                keep_ids=self._kept_ids(plan, model_name),
                emptied_tables=emptied_tables, label=plan['label'],
            )
            model = self._table_model(model_name)
            if model is not None:
                emptied_tables.add(model._table)
        if selection is not None or skipped_models:
            return
        seq_count = self._restart_sequences(plan)
        if seq_count:
            self.env.cr.commit()
            report.append(('sequences', None, seq_count))

    # ------------------------------------------------------------------
    # Category specific extra steps
    # ------------------------------------------------------------------

    def _forget_chart_template(self):
        """Mark companies left without any account as having no chart of
        accounts, so a new one can be installed from the accounting settings."""
        if 'chart_template' not in self.env['res.company']._fields or 'account.account' not in self.env:
            return
        relation = self.env['account.account']._fields['company_ids']
        cr = self.env.cr
        try:
            cr.execute(SQL(
                """
                UPDATE res_company c SET chart_template = NULL
                 WHERE c.chart_template IS NOT NULL
                   AND NOT EXISTS (SELECT 1 FROM %s WHERE %s = c.id)
                """,
                SQL.identifier(relation.relation), SQL.identifier(relation.relation, relation.column2),
            ))
            cr.commit()
        except Exception as e:
            cr.rollback()
            _logger.error('Data Remove: cannot reset the chart template of the companies: %s', e)

    def _remove(self, key, report, selection=None, only_models=None, conditions=None):
        self._run_plan(key, report, selection, only_models, conditions)
        if key == 'account_chart':
            self._forget_chart_template()

    # ------------------------------------------------------------------
    # Filtered cleanups
    # ------------------------------------------------------------------

    def _filter_plan(self, key):
        """Return the plan of ``key`` if it can be filtered, else raise."""
        plan = CLEANUP_PLANS.get(key)
        if not plan:
            raise UserError(self.env._('Unknown cleanup "%s".', key))
        spec = plan.get('filter')
        if not spec or self._table_model(spec['model']) is None:
            raise UserError(self.env._('The cleanup "%s" cannot be filtered.', plan['label']))
        return plan

    def _filter_info(self, plan):
        """Describe the filters of ``plan`` for the dashboard, or False."""
        spec = plan.get('filter')
        if not spec or self._table_model(spec['model']) is None:
            return False
        model = self.env[spec['model']]
        state_field = spec.get('state_field')
        states = []
        if state_field in model._fields:
            states = [list(item) for item in model._fields[state_field]._description_selection(self.env)]
        date_field = spec.get('date_field')
        selected_models = {spec['model']} | {name for name, __ in spec.get('related', [])}
        excluded = [
            self.env['ir.model']._get(name).name
            for name in (entry if isinstance(entry, str) else entry[0] for entry in plan['models'])
            if name not in selected_models and self._table_model(name) is not None
        ]
        return {
            'links': self._link_info(plan),
            'model': spec['model'],
            'optional_models': [
                model_name for model_name in plan.get('optional_models', []) if model_name in selected_models
            ],
            'document': self.env['ir.model']._get(spec['model']).name,
            'date_label': model.fields_get([date_field], ['string'])[date_field]['string'] if date_field else False,
            'has_company': spec.get('company_field', 'company_id') in model._fields,
            'states': states,
            'choices': self._filter_choices(plan),
            'search_groups': [
                [{'name': item['name'], 'label': item['label']} for item in group]
                for group in self._search_filter_groups(plan)
            ],
            'has_active': bool(spec.get('active_filter')) and 'active' in model._fields,
            'note': spec.get('note', ''),
            'excluded': excluded,
        }

    # usage filters of the master data ("never used"...)

    PRODUCT_USAGE = [
        ('sale.order.line', 'product_id'), ('purchase.order.line', 'product_id'),
        ('stock.move', 'product_id'), ('stock.move.line', 'product_id'), ('stock.quant', 'product_id'),
        ('stock.lot', 'product_id'), ('account.move.line', 'product_id'), ('pos.order.line', 'product_id'),
        ('mrp.production', 'product_id'), ('mrp.bom.line', 'product_id'), ('mrp.bom', 'product_id'),
    ]

    def _used_ids(self, references):
        """Return the ids in the columns ``references`` [(model, column)] of
        the installed models."""
        cr = self.env.cr
        ids = set()
        for model_name, column in references:
            model = self._table_model(model_name)
            if model is None or not column_exists(cr, model._table, column):
                continue
            cr.execute(SQL(
                'SELECT DISTINCT %s FROM %s WHERE %s IS NOT NULL',
                SQL.identifier(column), SQL.identifier(model._table), SQL.identifier(column),
            ))
            ids.update(row[0] for row in cr.fetchall())
        return ids

    def _used_product_templates(self):
        variants = self._used_ids(self.PRODUCT_USAGE)
        templates = self._used_ids([('mrp.bom', 'product_tmpl_id')])
        if variants:
            self.env.cr.execute(SQL(
                'SELECT DISTINCT product_tmpl_id FROM product_product WHERE id IN %s', tuple(variants),
            ))
            templates.update(row[0] for row in self.env.cr.fetchall())
        return list(templates)

    def _domain_product_used(self):
        return [('id', 'in', self._used_product_templates())]

    def _domain_product_unused(self):
        return [('id', 'not in', self._used_product_templates())]

    def _domain_product_with_vendors(self):
        return [('seller_ids', '!=', False)]

    def _domain_attribute_unused(self):
        return [('attribute_line_ids', '=', False)]

    def _domain_attribute_used(self):
        return [('attribute_line_ids', '!=', False)]

    def _domain_bom_used(self):
        if self._table_model('mrp.production') is None:
            return None
        return [('id', 'in', list(self._used_ids([('mrp.production', 'bom_id')])))]

    def _domain_bom_unused(self):
        if self._table_model('mrp.production') is None:
            return None
        return [('id', 'not in', list(self._used_ids([('mrp.production', 'bom_id')])))]

    def _domain_bom_archived_product(self):
        return [('product_tmpl_id.active', '=', False)]

    def _domain_account_with_entries(self):
        return [('id', 'in', list(self._used_ids([('account.move.line', 'account_id')])))]

    def _domain_account_without_entries(self):
        return [('id', 'not in', list(self._used_ids([('account.move.line', 'account_id')])))]

    def _domain_point_with_checks(self):
        if self._table_model('quality.check') is None:
            return None
        return [('id', 'in', list(self._used_ids([('quality.check', 'point_id')])))]

    def _domain_point_without_checks(self):
        if self._table_model('quality.check') is None:
            return None
        return [('id', 'not in', list(self._used_ids([('quality.check', 'point_id')])))]

    def _search_filter_groups(self, plan):
        """Return the filters of the list view (search view) of the filtered
        model of ``plan``, as groups (between separators) of ``{name, label,
        domain}``. Like in the list view, the filters of a group are combined
        with OR and the groups with AND. Date filters (the dialog has its own
        date range), group by and filters whose domain cannot be evaluated
        on the server are left out."""
        spec = plan['filter']
        model = self.env[spec['model']]
        groups = self._list_view_filter_groups(plan) if spec.get('search_filters', True) else []
        for extra_group in spec.get('extra_filters', []):
            group = []
            for name, label, method in extra_group:
                domain = getattr(self, method)()
                if domain is not None:
                    group.append({'name': name, 'label': label, 'domain': domain})
            if group:
                groups.append(group)
        return groups

    def _list_view_filter_groups(self, plan):
        """The groups of filters of the list view, see _search_filter_groups."""
        model = self.env[plan['filter']['model']]
        try:
            arch = model.get_views([(False, 'search')])['views']['search']['arch']
        except Exception:  # noqa: BLE001 - no usable search view
            return []
        today = fields.Date.context_today(self)
        eval_context = {
            'uid': self.env.uid,
            'user': self.env.user,
            'context': dict(self.env.context),
            'allowed_company_ids': self.env.companies.ids,
            'current_company_id': self.env.company.id,
            'context_today': lambda: today,
            'today': fields.Date.to_string(today),
            'current_date': fields.Date.to_string(today),
            'datetime': safe_datetime,
            'relativedelta': relativedelta,
            'time': safe_time,
        }
        groups, current = [], []
        for node in etree.fromstring(arch).iter('filter', 'separator'):
            if node.tag == 'separator':
                if current:
                    groups.append(current)
                current = []
                continue
            name, label, domain = node.get('name'), node.get('string'), node.get('domain')
            if (not name or not label or not domain or node.get('date')
                    or node.get('invisible') in ('1', 'True') or 'group_by' in (node.get('context') or '')):
                continue
            try:
                domain = safe_eval(domain, eval_context)
                model.search_count(domain, limit=1)  # the fields exist
            except Exception:  # noqa: BLE001 - JavaScript only expressions, unknown fields...
                continue
            if domain:
                current.append({'name': name, 'label': label, 'domain': domain})
        if current:
            groups.append(current)
        return groups

    def _filter_choices(self, plan):
        """Return ``[{field, label, options: [[value, label]]}]``: the extra
        filters of ``plan`` (``choices`` of its filter) on selection or
        many2one fields, with the values to choose from."""
        spec = plan['filter']
        choices = []
        for entry in spec.get('choices', []):
            path, label = (entry, None) if isinstance(entry, str) else entry
            model, field = self.env[spec['model']], None
            for name in path.split('.'):
                field = model._fields.get(name)
                if field is None:
                    break
                if field.relational:
                    model = self.env[field.comodel_name]
            if field is None:
                continue
            if field.type == 'selection':
                options = [list(item) for item in field._description_selection(self.env)]
            elif field.type in ('many2one', 'many2many'):
                records = self.env[field.comodel_name].sudo().with_context(active_test=False).search([], limit=200)
                options = [[record.id, record.display_name] for record in records]
            else:
                continue
            choices.append({
                'field': path,
                'label': label or field._description_string(self.env),
                'options': options,
            })
        return choices

    def _path_exists(self, model_name, path):
        """Whether the field path ``path`` exists from ``model_name`` (the
        fields of a link come from apps that may not be installed)."""
        model = self.env[model_name]
        for name in path.split('.'):
            field = model._fields.get(name)
            if field is None:
                return False
            if field.relational:
                model = self.env[field.comodel_name]
        return True

    def _available_links(self, plan):
        """Return ``{cleanup key: paths}`` of the links of ``plan`` whose
        documents and fields are installed."""
        links = {}
        for link_key, paths in plan['filter'].get('links', {}).items():
            target = CLEANUP_PLANS[link_key].get('filter')
            if not target or self._table_model(target['model']) is None:
                continue
            paths = [path for path in paths if self._path_exists(target['model'], path)]
            if paths:
                links[link_key] = paths
        return links

    def _link_info(self, plan):
        return [
            {'key': link_key, 'label': LINK_LABELS[link_key]}
            for link_key in self._available_links(plan)
        ]

    def _linked_selections(self, plan, root_ids, link_keys):
        """Return ``{cleanup key: selection}`` of the documents linked to the
        documents ``root_ids`` of ``plan`` through ``link_keys``."""
        links = self._available_links(plan)
        if any(link_key not in links for link_key in link_keys):
            raise UserError(self.env._('Invalid linked documents option.'))
        selections = {}
        for link_key in link_keys:
            target_plan = CLEANUP_PLANS[link_key]
            target = self.env[target_plan['filter']['model']].sudo().with_context(active_test=False)
            target_ids = target.search(
                Domain.OR([[(path, 'in', root_ids)] for path in links[link_key]])
            ).ids if root_ids else []
            selections[link_key] = self._record_selection(target_plan, target_ids)
        return selections

    def _run_selections(self, key, selection, link_keys, description):
        """Delete ``selection`` of the cleanup ``key`` and the documents
        linked to it through ``link_keys``, in dependency order."""
        plan = CLEANUP_PLANS[key]
        selections = {key: selection}
        selections.update(self._linked_selections(plan, selection[plan['filter']['model']], link_keys))
        order = {plan_key: index for index, plan_key in enumerate(REMOVE_ALL_ORDER)}
        keys = sorted(selections, key=lambda plan_key: order.get(plan_key, len(order)))
        descriptions = {
            plan_key: description if plan_key == key
            else self.env._('linked to the deleted %s', plan['label'])
            for plan_key in keys
        }
        return self._run_cleanup(keys, selections=selections, descriptions=descriptions)

    def _parse_filters(self, plan, filters):
        """Validate the ``filters`` sent by the dashboard and return them as
        ``{date_from, date_to, companies, states, choices, active}``."""
        _ = self.env._
        spec = plan['filter']
        filters = filters or {}
        try:
            date_from = fields.Date.to_date(filters.get('date_from') or None)
            date_to = fields.Date.to_date(filters.get('date_to') or None)
            company_ids = [int(company_id) for company_id in filters.get('company_ids') or []]
        except (TypeError, ValueError):
            raise UserError(_('Invalid filter values.')) from None
        if (date_from or date_to) and not spec.get('date_field'):
            raise UserError(_('This cleanup has no date filter.'))
        if date_from and date_to and date_from > date_to:
            raise UserError(_('The start date must be before the end date.'))
        info = self._filter_info(plan)
        states = list(filters.get('states') or [])
        allowed = {value for value, __ in info['states']}
        if any(state not in allowed for state in states) or (states and not spec.get('state_field')):
            raise UserError(_('Invalid status filter.'))
        options = {choice['field']: {value for value, __ in choice['options']} for choice in info['choices']}
        choices = {}
        for field_name, values in (filters.get('choices') or {}).items():
            values = list(values or [])
            if field_name not in options or any(value not in options[field_name] for value in values):
                raise UserError(_('Invalid filter values.'))
            if values:
                choices[field_name] = values
        active = filters.get('active') or False
        if active not in (False, 'active', 'archived') or (active and not info['has_active']):
            raise UserError(_('Invalid filter values.'))
        search_filters = list(filters.get('search_filters') or [])
        available = {item['name'] for group in info['search_groups'] for item in group}
        if any(name not in available for name in search_filters):
            raise UserError(_('Invalid filter values.'))
        return {
            'search_filters': search_filters,
            'date_from': date_from,
            'date_to': date_to,
            'companies': self.env['res.company'].sudo().browse(company_ids).exists(),
            'states': states,
            'choices': choices,
            'active': active,
        }

    def _local_midnight(self, day):
        """Return midnight of ``day`` in the user's timezone, as a UTC
        datetime string (domains are also sent to the web client)."""
        try:
            tz = ZoneInfo(self.env.user.tz or 'UTC')
        except (KeyError, ValueError):  # unknown timezone name
            tz = timezone.utc
        return fields.Datetime.to_string(
            datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
        )

    def _filter_domain(self, plan, filters):
        spec = plan['filter']
        model = self.env[spec['model']]
        parsed = self._parse_filters(plan, filters)
        domain = list(spec.get('domain', []))
        date_field = spec.get('date_field')
        date_from, date_to = parsed['date_from'], parsed['date_to']
        if date_field and model._fields[date_field].type == 'datetime':
            if date_from:
                domain.append((date_field, '>=', self._local_midnight(date_from)))
            if date_to:
                domain.append((date_field, '<', self._local_midnight(date_to + timedelta(days=1))))
        elif date_field:
            if date_from:
                domain.append((date_field, '>=', fields.Date.to_string(date_from)))
            if date_to:
                domain.append((date_field, '<=', fields.Date.to_string(date_to)))
        company_field = spec.get('company_field', 'company_id')
        companies = parsed['companies']
        if companies and company_field in model._fields:
            domain.append((company_field, 'in', companies.ids))
            others = self.env['res.company'].sudo().search([('id', 'not in', companies.ids)])
            if spec.get('only_companies') and others:
                # records shared with another company are kept
                domain.append((company_field, 'not in', others.ids))
        if parsed['states']:
            domain.append((spec['state_field'], 'in', parsed['states']))
        for field_name, values in parsed['choices'].items():
            domain.append((field_name, 'in', values))
        if parsed['active']:
            domain.append(('active', '=', parsed['active'] == 'active'))
        if parsed['search_filters']:
            for group in self._search_filter_groups(plan):
                chosen = [item['domain'] for item in group if item['name'] in parsed['search_filters']]
                if chosen:
                    domain = list(Domain.AND([domain, Domain.OR(chosen)]))
        return domain

    def _filter_description(self, plan, filters):
        """Human readable summary of ``filters``, for the result log."""
        _ = self.env._
        parsed = self._parse_filters(plan, filters)
        info = self._filter_info(plan)
        parts = []
        if parsed['date_from'] or parsed['date_to']:
            parts.append(_(
                '%(field)s %(start)s → %(end)s',
                field=info['date_label'],
                start=fields.Date.to_string(parsed['date_from']) if parsed['date_from'] else '…',
                end=fields.Date.to_string(parsed['date_to']) if parsed['date_to'] else '…',
            ))
        if parsed['companies']:
            parts.append(', '.join(parsed['companies'].mapped('name')))
        if parsed['states']:
            labels = dict(info['states'])
            parts.append(', '.join(labels[state] for state in parsed['states']))
        for choice in info['choices']:
            if choice['field'] in parsed['choices']:
                labels = dict((value, label) for value, label in choice['options'])
                parts.append('%s: %s' % (choice['label'], ', '.join(
                    str(labels[value]) for value in parsed['choices'][choice['field']]
                )))
        if parsed['active']:
            parts.append(_('Active') if parsed['active'] == 'active' else _('Archived'))
        labels = [item['label'] for group in info['search_groups'] for item in group if item['name'] in parsed['search_filters']]
        if labels:
            parts.append(', '.join(labels))
        return '; '.join(parts) or _('no filter')

    def _requirement_columns(self, model_names):
        """Return ``{child model: {parent model: [columns]}}`` among
        ``model_names``: the foreign key columns through which the records of
        a child must be deleted with their parent, because the database
        deletes them with it (on delete cascade) or because they would stop
        it from being deleted (on delete restrict). Records that only lose
        their link (on delete set null) are not required."""
        tables = {}
        for model_name in model_names:
            model = self._table_model(model_name)
            if model is not None:
                tables[model._table] = model_name
        if not tables:
            return {}
        self.env.cr.execute(SQL(
            """
            SELECT DISTINCT child.relname, parent.relname, att.attname
              FROM pg_constraint con
              JOIN pg_class child ON child.oid = con.conrelid
              JOIN pg_class parent ON parent.oid = con.confrelid
              JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1]
             WHERE con.contype = 'f'
               AND con.conrelid != con.confrelid
               AND array_length(con.conkey, 1) = 1
               AND con.confdeltype IN ('c', 'r', 'a')
               AND child.relname IN %s
               AND parent.relname IN %s
            """,
            tuple(tables), tuple(tables),
        ))
        columns = {}
        for child, parent, column in self.env.cr.fetchall():
            columns.setdefault(tables[child], {}).setdefault(tables[parent], []).append(column)
        return columns

    def _model_requirements(self, model_names):
        """Return ``{child model: [parent models]}`` among ``model_names``,
        see _requirement_columns."""
        return {
            child: list(parents)
            for child, parents in self._requirement_columns(model_names).items()
        }

    def _required_conditions(self, chosen, models, all_models):
        """Return ``{model: SQL condition}`` for the ``models`` that are only
        deleted because a model of ``chosen`` requires it: only their records
        linked to the deleted records of their parents are deleted, not the
        whole table (e.g. the quants of the deleted lots, not every quant)."""
        columns = self._requirement_columns(all_models)
        conditions = {}

        def condition(model_name):  # None: the whole table is deleted
            if model_name in chosen:
                return None
            if model_name in conditions:
                return conditions[model_name]
            conditions[model_name] = SQL('FALSE')  # guard against cycles
            table = self._table_model(model_name)._table
            parts = []
            for parent, parent_columns in columns.get(model_name, {}).items():
                if parent not in models:
                    continue
                parent_condition = condition(parent)
                parent_table = self._table_model(parent)._table
                for column in parent_columns:
                    if parent_condition is None:
                        parts.append(SQL('%s IS NOT NULL', SQL.identifier(table, column)))
                    else:
                        parts.append(SQL(
                            '%s IN (SELECT id FROM %s WHERE %s)',
                            SQL.identifier(table, column), SQL.identifier(parent_table), parent_condition,
                        ))
            conditions[model_name] = SQL('(%s)', SQL(' OR ').join(parts)) if parts else SQL('FALSE')
            return conditions[model_name]

        return {model_name: condition(model_name) for model_name in models if model_name not in chosen}

    def _with_required_models(self, models, all_models):
        """Add to ``models`` the models of ``all_models`` that must be deleted
        with them (see _model_requirements), in the order of ``all_models``."""
        requirements = self._model_requirements(all_models)
        selected = set(models)
        changed = True
        while changed:
            changed = False
            for child, parents in requirements.items():
                if child not in selected and selected.intersection(parents):
                    selected.add(child)
                    changed = True
        return [model_name for model_name in all_models if model_name in selected]

    def _plan_requirements(self, plan, model_names):
        """Return ``{child: [parents]}`` among ``model_names`` for ``plan``:
        the requirements of the database (see _model_requirements) without
        the optional models, plus the dependent lines and their parent."""
        optional = set(plan.get('optional_models', []))
        requirements = {
            child: parents for child, parents in self._model_requirements(model_names).items()
            if child not in optional
        }
        for model_name, column in plan.get('dependent_lines', {}).items():
            if model_name in optional or model_name not in model_names:
                continue
            parent = self.env[model_name]._fields[column].comodel_name
            if parent in model_names and parent not in requirements.setdefault(model_name, []):
                requirements[model_name].append(parent)
        return requirements

    def _plan_closure(self, plan, chosen, all_models):
        """``chosen`` with the models of ``all_models`` that must be deleted
        with them for ``plan``, in the order of ``all_models``."""
        requirements = self._plan_requirements(plan, all_models)
        selected = set(chosen)
        changed = True
        while changed:
            changed = False
            for child, parents in requirements.items():
                if child not in selected and selected.intersection(parents):
                    selected.add(child)
                    changed = True
        return [model_name for model_name in all_models if model_name in selected]

    def _deletable_ids(self, model_name, ids=None, ignore_tables=(), keep_ids=()):
        """Return the ids among ``ids`` (all records when None) of
        ``model_name`` that no record of another table than
        ``ignore_tables`` stops from being deleted (on delete restrict)."""
        model = self._table_model(model_name)
        if model is None or ids == []:
            return []
        table = model._table
        cr = self.env.cr
        cr.execute(SQL(
            """
            SELECT child.relname, att.attname
              FROM pg_constraint con
              JOIN pg_class child ON child.oid = con.conrelid
              JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1]
             WHERE con.contype = 'f' AND con.confrelid = %s::regclass AND con.conrelid != con.confrelid
               AND array_length(con.conkey, 1) = 1 AND con.confdeltype IN ('r', 'a')
            """,
            table,
        ))
        conditions = [
            SQL('NOT EXISTS (SELECT 1 FROM %s WHERE %s = %s)',
                SQL.identifier(child), SQL.identifier(child, column), SQL.identifier(table, 'id'))
            for child, column in cr.fetchall() if child not in ignore_tables
        ]
        if ids is not None:
            conditions.append(SQL('%s IN %s', SQL.identifier(table, 'id'), tuple(ids)))
        if keep_ids:
            conditions.append(SQL('%s NOT IN %s', SQL.identifier(table, 'id'), tuple(keep_ids)))
        cr.execute(SQL(
            'SELECT id FROM %s%s', SQL.identifier(table),
            SQL(' WHERE %s', SQL(' AND ').join(conditions)) if conditions else SQL(),
        ))
        return [row[0] for row in cr.fetchall()]

    def _dependent_conditions(self, plan, models):
        """Return ``{model: SQL}``: for the dependent lines among ``models``,
        only those of the parent records deleted by a full cleanup of the
        ``models`` (see dependent_lines)."""
        conditions = {}
        dependents = plan.get('dependent_lines', {})
        chosen = [model_name for model_name in dependents if model_name in models and self._table_model(model_name)]
        ignore = {self._table_model(model_name)._table for model_name in chosen}
        deletable = {}
        for model_name in chosen:
            column = dependents[model_name]
            parent = self.env[model_name]._fields[column].comodel_name
            if parent not in models:
                continue
            if parent not in deletable:
                deletable[parent] = self._deletable_ids(
                    parent, ignore_tables=ignore, keep_ids=self._kept_ids(plan, parent),
                )
            table = self._table_model(model_name)._table
            conditions[model_name] = SQL(
                '%s IN %s', SQL.identifier(table, column), tuple(deletable[parent]),
            ) if deletable[parent] else SQL('FALSE')
        return conditions

    def _refine_dependents(self, plan, selection, models=None):
        """In a filtered ``selection``, keep only the dependent lines of the
        parent records it actually deletes. ``models``: the chosen models
        (default: all but the optional ones)."""
        dependents = plan.get('dependent_lines', {})
        if not dependents:
            return selection
        optional = set(plan.get('optional_models', []))
        chosen = {
            model_name for model_name in dependents
            if model_name in selection and (model_name in models if models is not None else model_name not in optional)
        }
        cr = self.env.cr
        for model_name, column in dependents.items():
            if not selection.get(model_name):
                continue
            parent = self.env[model_name]._fields[column].comodel_name
            ignore = {self._table_model(name)._table for name in chosen | {model_name}}
            deletable = self._deletable_ids(parent, selection.get(parent) or [], ignore_tables=ignore)
            if not deletable:
                selection[model_name] = []
                continue
            table = self._table_model(model_name)._table
            cr.execute(SQL(
                'SELECT id FROM %s WHERE id IN %s AND %s IN %s',
                SQL.identifier(table), tuple(selection[model_name]), SQL.identifier(column), tuple(deletable),
            ))
            selection[model_name] = [row[0] for row in cr.fetchall()]
        return selection

    def _filter_models(self, plan):
        """The installed models a filtered cleanup of ``plan`` can delete:
        its filtered model first, then the related ones."""
        spec = plan['filter']
        return [spec['model']] + [
            model_name for model_name, __ in spec.get('related', [])
            if self._table_model(model_name) is not None
        ]

    def _restrict_selection(self, plan, selection, models):
        """Keep only ``models`` (always with the filtered model; default: all
        but the optional ones) in ``selection``."""
        root = plan['filter']['model']
        if models is None:
            optional = set(plan.get('optional_models', []))
            models = [model_name for model_name in selection if model_name not in optional]
        selection = {model_name: ids for model_name, ids in selection.items() if model_name == root or model_name in models}
        return self._refine_dependents(plan, selection, list(selection))

    def _filtered_selection(self, plan, filters):
        """Return ``{model: ids}`` of the documents matching ``filters`` and
        of their related records."""
        root = self.env[plan['filter']['model']].sudo().with_context(active_test=False)
        return self._record_selection(plan, root.search(self._filter_domain(plan, filters)).ids, filters)

    def _record_selection(self, plan, root_ids, filters=None):
        """Return ``{model: ids}`` of the documents ``root_ids`` of the
        filtered model of ``plan`` and of their related records, without the
        records the cleanup never deletes. A related model given as
        ``{'company': path}`` takes the records of the companies of the
        ``filters`` (all of them without a company filter); it is left out
        when the documents are not chosen with filters."""
        spec = plan['filter']
        root_ids = self.env[spec['model']].sudo().browse(root_ids).exists().ids
        root_ids = [record_id for record_id in root_ids if record_id not in self._kept_ids(plan, spec['model'])]
        selection = {spec['model']: root_ids}
        for model_name, paths in spec.get('related', []):
            if self._table_model(model_name) is None:
                continue
            related = self.env[model_name].sudo().with_context(active_test=False)
            if isinstance(paths, dict):
                if filters is None:
                    continue
                parsed = self._parse_filters(plan, filters)
                # "everything of the companies" only when chosen by company alone
                if any(parsed[name] for name in (
                    'date_from', 'date_to', 'states', 'choices', 'active', 'search_filters',
                )):
                    continue
                companies = parsed['companies']
                ids = related.search([(paths['company'], 'in', companies.ids)] if companies else []).ids
            else:
                ids = related.search(
                    Domain.OR([[(path, 'in', root_ids)] for path in paths])
                ).ids if root_ids else []
            kept = self._kept_ids(plan, model_name)
            selection[model_name] = [record_id for record_id in ids if record_id not in kept]
        return self._refine_dependents(plan, selection)

    def _cleanup_orphans(self, report):
        """Delete messages, activities, followers, ratings, attachments and XML
        ids whose record no longer exists, e.g. because it was deleted with SQL
        above (SQL deletes bypass the ORM that would normally remove them)."""
        cr = self.env.cr
        for orphan_model, model_column in ORPHAN_TABLES:
            model = self._table_model(orphan_model)
            if model is None or not table_exists(cr, model._table):
                continue
            orphan_table = model._table
            total = 0
            try:
                cr.execute(SQL(
                    'SELECT DISTINCT %s FROM %s WHERE %s IS NOT NULL',
                    SQL.identifier(model_column), SQL.identifier(orphan_table), SQL.identifier(model_column),
                ))
                for (res_model,) in cr.fetchall():
                    target = self._table_model(res_model)
                    if target is None or not table_exists(cr, target._table):
                        continue
                    condition = SQL(
                        '%s = %s AND %s > 0 AND NOT EXISTS (SELECT 1 FROM %s x WHERE x.id = %s)',
                        SQL.identifier(orphan_table, model_column), res_model,
                        SQL.identifier(orphan_table, 'res_id'),
                        SQL.identifier(target._table), SQL.identifier(orphan_table, 'res_id'),
                    )
                    if orphan_model == 'ir.attachment':
                        # through the ORM, so the stored files are garbage collected
                        cr.execute(SQL('SELECT id FROM ir_attachment WHERE %s', condition))
                        ids = [row[0] for row in cr.fetchall()]
                        self.env['ir.attachment'].sudo().browse(ids).unlink()
                        total += len(ids)
                    else:
                        cr.execute(SQL('DELETE FROM %s WHERE %s', SQL.identifier(orphan_table), condition))
                        total += cr.rowcount
                cr.commit()
            except Exception as e:
                cr.rollback()
                _logger.warning('Data Remove: cannot clean up orphan %s: %s', orphan_model, e)
                report.append(('failed', orphan_model, self._failure_reason(e)))
                continue
            if total:
                report.append(('deleted', orphan_model, total))

    # ------------------------------------------------------------------
    # Result reporting
    # ------------------------------------------------------------------

    def _format_report(self, sections):
        _ = self.env._
        lines = []
        for label, report, plan_label in sections:
            lines.append(label)
            for status, model_name, detail in report:
                if status == 'deleted':
                    lines.append(_('  ✔ %(model)s: %(count)s record(s) deleted', model=model_name, count=detail))
                elif status == 'kept':
                    count, protected, used_by = detail
                    reasons = []
                    if protected:
                        reasons.append(_('%s needed by installed apps', protected))
                    if used_by:
                        reasons.append(_('still used by %s', ', '.join(self._describe_table(t, plan_label) for t in used_by)))
                    lines.append(_(
                        '  ⚠ %(model)s: %(count)s record(s) kept, %(reason)s',
                        model=model_name, count=count, reason='; '.join(reasons) or _('not deletable'),
                    ))
                elif status == 'failed':
                    lines.append(_('  ✘ %(model)s: NOT deleted, %(reason)s', model=model_name, reason=detail))
                elif status == 'sequences':
                    lines.append(_('  ↺ %(count)s sequence(s) restarted', count=detail))
            skipped = [model_name for status, model_name, __ in report if status == 'skipped']
            if skipped:
                lines.append(_('  – skipped (not installed): %s', ', '.join(skipped)))
            if not report:
                lines.append(_('  nothing to do'))
            lines.append('')
        return '\n'.join(lines).rstrip()

    def _run_cleanup(self, keys, selections=None, descriptions=None, only_models=None, conditions=None):
        """Run the cleanup ``keys``, store the detailed result and return a
        summary for the dashboard notification. ``selections`` ``{key:
        selection}`` and their ``descriptions`` restrict cleanups to some
        records; ``only_models`` ``{key: models}`` to some of their models,
        and ``conditions`` ``{key: {model: SQL}}`` to some of their records."""
        _ = self.env._
        selections = selections or {}
        descriptions = descriptions or {}
        only_models = only_models or {}
        conditions = conditions or {}
        sections = []
        for key in keys:
            report = []
            self._remove(key, report, selections.get(key), only_models.get(key), conditions.get(key))
            label = CLEANUP_PLANS[key]['label']
            if descriptions.get(key):
                label = _('%(label)s (filtered: %(filters)s)', label=label, filters=descriptions[key])
            elif key in only_models:
                label = _('%(label)s (only: %(models)s)', label=label, models=', '.join(only_models[key]))
            sections.append((label, report, CLEANUP_PLANS[key]['label']))
        orphans = []
        self._cleanup_orphans(orphans)
        sections.append((_('Orphan Cleanup (messages, attachments, ... of deleted records)'), orphans, None))
        # Invalidate the ORM caches after raw SQL deletions to prevent stale
        # references from causing errors in subsequent operations.
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        entries = [entry for __, report, __ in sections[:-1] for entry in report]
        deleted = sum(detail for status, __, detail in entries if status == 'deleted')
        failed = [model_name for status, model_name, __ in entries + orphans if status == 'failed']
        in_use = [model_name for status, model_name, detail in entries if status == 'kept' and detail[2]]
        # Log for permanent audit trail
        _logger.info(
            'Data Remove: user %s (id=%s) ran cleanup for %s — '
            '%s record(s) deleted, %s table(s) failed',
            self.env.user.login, self.env.user.id,
            f'{keys} {descriptions or ""} {only_models or ""}'.strip(), deleted, len(failed),
        )
        message = _('%s record(s) deleted.', deleted)
        if failed:
            message += ' ' + _(
                '%(failed)s table(s) could NOT be emptied: %(models)s.',
                failed=len(failed), models=', '.join(failed),
            )
        if in_use:
            message += ' ' + _('Some records were kept because they are still in use: %s.', ', '.join(in_use))
        warn = bool(failed or in_use)
        log = self.env['data.remove.log'].sudo().create({
            'name': ', '.join(label for label, __, plan_label in sections if plan_label),
            'user_id': self.env.uid,
            'source': self.env.context.get('data_remove_source', 'dashboard'),
            'preset_id': self.env.context.get('data_remove_preset_id'),
            'deleted': deleted,
            'failed': len(failed),
            'state': 'warning' if warn else 'success',
            'result': self._format_report(sections),
        })
        return {
            'title': _('Completed with warnings') if warn else _('Completed'),
            'message': message,
            'type': 'warning' if warn else 'success',
            'log_id': log.id,
        }

    def _count_plan(self, plan, model_names=None, extra_conditions=None):
        """Return ``[{model, label, count}]`` for the models a dashboard card
        shows (or ``model_names``): the records the cleanup would delete
        (protected ones excluded)."""
        wheres = {}
        for entry in plan['models']:
            model_name, where = (entry, None) if isinstance(entry, str) else entry
            wheres[model_name] = where
        cr = self.env.cr
        rows = []
        for model_name in model_names or plan.get('count_models') or list(wheres):
            model = self._table_model(model_name)
            if model is None:
                continue
            conditions = [wheres[model_name]] if wheres.get(model_name) else []
            if extra_conditions and model_name in extra_conditions:
                conditions.append(extra_conditions[model_name])
            keep_ids = self._kept_ids(plan, model_name)
            if keep_ids:
                conditions.append(SQL('%s NOT IN %s', SQL.identifier(model._table, 'id'), tuple(keep_ids)))
            cr.execute(SQL(
                'SELECT COUNT(*) FROM %s%s', SQL.identifier(model._table),
                SQL(' WHERE %s', SQL(' AND ').join(conditions)) if conditions else SQL(),
            ))
            count = cr.fetchone()[0]
            rows.append({
                'model': model_name,
                'label': self.env['ir.model']._get(model_name).name or model_name,
                'count': count,
            })
        return rows

    # ------------------------------------------------------------------
    # Dashboard (called from the client action)
    # ------------------------------------------------------------------

    @api.model
    def get_dashboard_data(self):
        """Return the cards of the dashboard with the current record counts."""
        self._ensure_admin()
        self._sync_record_actions()
        _ = self.env._
        group_labels = {
            'transactional': _('Transactional Data'),
            'master': _('Configuration and Master Data'),
            'communication': _('Messages'),
        }
        groups = []
        hidden = 0
        remove_all_total = 0
        for group_key, keys in DASHBOARD_GROUPS:
            cards = []
            for key in keys:
                plan = CLEANUP_PLANS[key]
                rows = self._count_plan(plan)
                if not rows:
                    hidden += 1  # none of its apps is installed
                    continue
                total = sum(row['count'] for row in rows)
                if key in REMOVE_ALL_ORDER:
                    remove_all_total += total
                cards.append({
                    'key': key,
                    'label': plan['label'],
                    'icon': plan['icon'],
                    'description': plan['description'],
                    'rows': rows,
                    'total': total,
                    'in_remove_all': key in REMOVE_ALL_ORDER,
                    'filter': self._filter_info(plan),
                })
            if cards:
                groups.append({'key': group_key, 'label': group_labels[group_key], 'cards': cards})
        companies = self.env['res.company'].sudo().search([])
        last_log = self.env['data.remove.log'].search([], limit=1)
        return {
            'groups': groups,
            'companies': [{'id': company.id, 'name': company.name} for company in companies],
            'hidden': hidden,
            'remove_all_total': remove_all_total,
            'last_run': fields.Datetime.to_string(last_log.date) if last_log else False,
            'last_result': last_log.result or False,
            'presets': self._dashboard_presets(),
        }

    def _run_details(self, key, filters, options):
        """Describe ``run_cleanup(key, filters, options)`` as rows ``{icon,
        label, value}`` for the preset cards (``filters`` may hold
        ``older_than_days`` instead of dates)."""
        _ = self.env._
        options = options or {}
        if key == 'all':
            keys = options.get('keys')
            return [{
                'icon': 'fa-th-large',
                'label': _('Categories'),
                'value': ', '.join(CLEANUP_PLANS[k]['label'] for k in keys if k in CLEANUP_PLANS)
                if keys is not None else _('Every transactional category'),
            }]
        plan = CLEANUP_PLANS.get(key)
        if not plan:
            return []
        if filters is None:
            models = options.get('models')
            return [{
                'icon': 'fa-table',
                'label': _('Tables'),
                'value': ', '.join(self.env['ir.model']._get(name).name or name for name in models)
                if models is not None else _('Every table of the category'),
            }]
        if not plan.get('filter') or self._table_model(plan['filter']['model']) is None:
            return [{'icon': 'fa-exclamation-triangle', 'label': _('Not available'), 'value': _('The app is not installed')}]
        info = self._filter_info(plan)
        rows = []
        if filters.get('older_than_days'):
            date_value = _('Older than %s days', filters['older_than_days'])
        elif filters.get('date_from') or filters.get('date_to'):
            date_value = '%s → %s' % tuple(
                format_date(self.env, filters[name]) if filters.get(name) else '…'
                for name in ('date_from', 'date_to')
            )
        else:
            date_value = _('Any date')
        if info['date_label']:
            rows.append({'icon': 'fa-calendar', 'label': info['date_label'], 'value': date_value})
        if info['states']:
            labels = dict(info['states'])
            rows.append({
                'icon': 'fa-flag-o',
                'label': _('Status'),
                'value': ', '.join(labels.get(state, state) for state in filters.get('states') or []) or _('Any status'),
            })
        companies = self.env['res.company'].sudo().browse(filters.get('company_ids') or []).exists()
        if companies:
            rows.append({'icon': 'fa-building-o', 'label': _('Companies'), 'value': ', '.join(companies.mapped('name'))})
        elif plan['filter'].get('only_companies'):
            rows.append({'icon': 'fa-building-o', 'label': _('Companies'), 'value': _('All companies')})
        for choice in info['choices']:
            values = (filters.get('choices') or {}).get(choice['field'])
            if values:
                labels = dict((value, label) for value, label in choice['options'])
                rows.append({'icon': 'fa-tag', 'label': choice['label'], 'value': ', '.join(
                    str(labels.get(value, value)) for value in values
                )})
        chosen = [
            item['label'] for group in info['search_groups'] for item in group
            if item['name'] in (filters.get('search_filters') or [])
        ]
        if chosen:
            rows.append({'icon': 'fa-filter', 'label': _('Filters'), 'value': ', '.join(chosen)})
        if filters.get('active'):
            rows.append({
                'icon': 'fa-archive',
                'label': _('Active'),
                'value': _('Active only') if filters['active'] == 'active' else _('Archived only'),
            })
        models = options.get('models')
        if models is not None and set(models) != set(self._filter_models(plan)):
            rows.append({'icon': 'fa-table', 'label': _('Tables'), 'value': ', '.join(
                self.env['ir.model']._get(name).name or name for name in models
            )})
        links = [LINK_SHORT_LABELS[link] for link in options.get('links') or [] if link in LINK_SHORT_LABELS]
        if links:
            rows.append({'icon': 'fa-link', 'label': _('Also deletes'), 'value': ', '.join(links)})
        return rows

    def _dashboard_presets(self):
        presets = []
        _ = self.env._
        schedules = {
            'days': (_('Every day'), _('Every %s days')),
            'weeks': (_('Every week'), _('Every %s weeks')),
            'months': (_('Every month'), _('Every %s months')),
        }
        state_labels = dict(self.env['data.remove.log']._fields['state']._description_selection(self.env))
        for preset in self.env['data.remove.preset'].search([]):
            plan = CLEANUP_PLANS.get(preset.cleanup_key)
            presets.append({
                'id': preset.id,
                'name': preset.name,
                'summary': preset.summary,
                'cleanup_label': plan['label'] if plan else _('Delete All Transactional Data'),
                'cleanup_icon': plan['icon'] if plan else 'fa-trash-o',
                'filtered': preset.is_filtered,
                'details': self._run_details(
                    preset.cleanup_key, preset._effective_filters(relative_label=True), preset.options or {},
                ),
                'scheduled': preset.scheduled,
                'schedule': (
                    schedules[preset.interval_type][0] if preset.interval_number == 1
                    else schedules[preset.interval_type][1] % preset.interval_number
                ) if preset.scheduled else False,
                'next_run': fields.Datetime.to_string(preset.next_run) if preset.scheduled and preset.next_run else False,
                'last_run': fields.Datetime.to_string(preset.last_run) if preset.last_run else False,
                'last_state': preset.last_state or False,
                'last_state_label': state_labels.get(preset.last_state, ''),
            })
        return presets

    def _record_action_models(self):
        """Return ``{model: cleanup key}`` of the installed documents that get
        a "Delete permanently" action in their list views. Messages have none:
        a list of messages mixes chatter and Discuss messages."""
        models = {}
        for key, plan in CLEANUP_PLANS.items():
            spec = plan.get('filter')
            if (spec and spec['model'] != 'mail.message' and spec.get('list_action', True)
                    and self._table_model(spec['model']) is not None):
                models.setdefault(spec['model'], key)
        return models

    @api.model
    def _sync_record_actions(self):
        """Create the "Delete permanently" action of the list views of the
        installed documents. Called when the dashboard is opened: this module
        only depends on web, so it is loaded before the apps whose documents
        get the action, and apps can be installed later. The actions belong to
        this module, so they are removed with it."""
        group = self.env.ref('base.group_system')
        for model_name in self._record_action_models():
            xml_name = 'record_action_' + model_name.replace('.', '_')
            if self.env.ref(f'data_remove.{xml_name}', raise_if_not_found=False):
                continue
            model = self.env['ir.model']._get(model_name)
            action = self.env['ir.actions.server'].sudo().create({
                'name': 'Delete permanently',
                'model_id': model.id,
                'binding_model_id': model.id,
                'binding_view_types': 'list',
                'state': 'code',
                'code': "action = env['data.remove.records'].action_open(records)",
                'group_ids': [Command.link(group.id)],
            })
            self.env['ir.model.data'].sudo().create({
                'module': 'data_remove',
                'name': xml_name,
                'model': 'ir.actions.server',
                'res_id': action.id,
                'noupdate': True,
            })

    @api.model
    def get_model_records_action(self, key, model_name, filters=None, link_key=None):
        """Return a list view of the records of ``model_name`` that the
        cleanup ``key`` deletes: those counted on its card, or with
        ``filters`` those of the filtered cleanup (of its linked documents
        ``link_key``). Only to look at them: nothing is deleted from it."""
        self._ensure_admin()
        _ = self.env._
        plan = CLEANUP_PLANS.get(key)
        if not plan:
            raise UserError(_('Unknown cleanup "%s".', key))
        if filters is not None:
            selection = self._filtered_selection(self._filter_plan(key), filters)
            if link_key:
                selection = self._linked_selections(plan, selection[plan['filter']['model']], [link_key])[link_key]
            if model_name not in selection:
                raise UserError(_('Invalid table.'))
            domain = [('id', 'in', selection[model_name])]
            label = CLEANUP_PLANS[link_key]['label'] if link_key else plan['label']
        else:
            wheres = {
                (entry if isinstance(entry, str) else entry[0]): (None if isinstance(entry, str) else entry[1])
                for entry in plan['models']
            }
            model = self._table_model(model_name)
            if model_name not in wheres or model is None:
                raise UserError(_('Invalid table.'))
            conditions = [wheres[model_name]] if wheres[model_name] else []
            keep_ids = self._kept_ids(plan, model_name)
            if keep_ids:
                conditions.append(SQL('%s NOT IN %s', SQL.identifier(model._table, 'id'), tuple(keep_ids)))
            if conditions:
                self.env.cr.execute(SQL(
                    'SELECT id FROM %s WHERE %s', SQL.identifier(model._table), SQL(' AND ').join(conditions),
                ))
                domain = [('id', 'in', [row[0] for row in self.env.cr.fetchall()])]
            else:
                domain = []
            label = plan['label']
        return {
            'action': {
                'type': 'ir.actions.act_window',
                'name': _('%(model)s (%(cleanup)s)', model=self.env['ir.model']._get(model_name).name, cleanup=label),
                'res_model': model_name,
                'views': [[False, 'list'], [False, 'form']],
                'domain': domain,
                'context': {'active_test': False, 'create': False},
                'target': 'current',
            },
            'visibility': self._visibility(model_name, domain),
        }

    def _visibility(self, model_name, domain):
        """Return ``{total, visible, hidden}``: the records of ``domain`` (all
        deleted by the cleanup, which ignores access rights) and how many of
        them the user sees in the list view."""
        model = self.env[model_name].with_context(active_test=False)
        total = model.sudo().search_count(domain)
        try:
            visible = model.search_count(domain)
        except AccessError:
            visible = 0
        return {'total': total, 'visible': visible, 'hidden': total - visible}

    @api.model
    def get_records_action(self, key, filters):
        """Return a list view of the documents of ``key`` matching
        ``filters``, to review them or delete a selection of them."""
        self._ensure_admin()
        plan = self._filter_plan(key)
        spec = plan['filter']
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('%s to clean up', self.env['ir.model']._get(spec['model']).name),
            'res_model': spec['model'],
            'views': [[False, 'list'], [False, 'form']],
            'domain': self._filter_domain(plan, filters),
            'context': {'active_test': False, 'create': False},
            'target': 'current',
        }

    def _selection_rows(self, selection):
        rows = [
            {
                'model': model_name,
                'label': self.env['ir.model']._get(model_name).name or model_name,
                'count': len(ids),
            }
            for model_name, ids in selection.items()
        ]
        return {'rows': rows, 'total': sum(row['count'] for row in rows)}

    def _selection_preview(self, plan, selection):
        """Return the counts of ``selection`` and of every available link."""
        root_ids = selection[plan['filter']['model']]
        links = self._linked_selections(plan, root_ids, list(self._available_links(plan)))
        return {
            **self._selection_rows(selection),
            'requires': self._plan_requirements(plan, list(selection)),
            'links': [
                {'key': link_key, 'label': LINK_LABELS[link_key], **self._selection_rows(link_selection)}
                for link_key, link_selection in links.items()
            ],
        }

    @api.model
    def preview_cleanup(self, key, filters):
        """Return what a cleanup ``key`` filtered with ``filters`` deletes,
        and what each linked documents option would add."""
        self._ensure_admin()
        plan = self._filter_plan(key)
        return self._selection_preview(plan, self._filtered_selection(plan, filters))

    @api.model
    def get_plan_tables(self, key):
        """Return the record counts of every model of the cleanup ``key``,
        to choose which of them "Delete all" empties."""
        self._ensure_admin()
        plan = CLEANUP_PLANS.get(key)
        if not plan:
            raise UserError(self.env._('Unknown cleanup "%s".', key))
        model_names = [entry if isinstance(entry, str) else entry[0] for entry in plan['models']]
        installed = [row['model'] for row in self._count_plan(plan, model_names)]
        # dependent lines: only those of the records deleted with them
        dependent = self._dependent_conditions(plan, installed)
        rows = self._count_plan(plan, installed, dependent)
        requirements = self._plan_requirements(plan, installed)
        # records of a required table linked to its parents: what is deleted
        # when the table is only checked because a parent requires it
        linked = self._required_conditions(set(installed) - set(requirements), installed, installed)
        linked.update(dependent)
        linked_counts = {
            row['model']: row['count']
            for row in self._count_plan(plan, list(requirements), linked)
        } if requirements else {}
        optional = set(plan.get('optional_models', []))
        for row in rows:
            row['required_by'] = requirements.get(row['model'], [])
            row['linked_count'] = linked_counts.get(row['model'], row['count'])
            row['optional'] = row['model'] in optional
        return rows

    def _check_run(self, key, filters, options):
        """Raise UserError unless ``run_cleanup(key, filters, options)`` is
        valid. Nothing is computed or deleted."""
        _ = self.env._
        options = options or {}
        if filters is not None:
            plan = self._filter_plan(key)
            self._parse_filters(plan, filters)
            if not set(options.get('links') or []) <= set(self._available_links(plan)):
                raise UserError(_('Invalid linked documents option.'))
            models = options.get('models')
            if models is not None and (
                not set(models) <= set(self._filter_models(plan)) or plan['filter']['model'] not in models
            ):
                raise UserError(_('Invalid tables.'))
            return
        if key == 'all':
            if options.get('keys') is not None and not set(options['keys']) <= set(REMOVE_ALL_ORDER):
                raise UserError(_('Invalid cleanups.'))
            return
        if key not in CLEANUP_PLANS:
            raise UserError(_('Unknown cleanup "%s".', key))
        if options.get('models') is not None:
            plan_models = {entry if isinstance(entry, str) else entry[0] for entry in CLEANUP_PLANS[key]['models']}
            if not set(options['models']) <= plan_models:
                raise UserError(_('Invalid tables.'))

    def _execute(self, key, filters, options):
        """Validate and run a cleanup, see run_cleanup."""
        _ = self.env._
        self._check_run(key, filters, options)
        options = options or {}
        if filters is not None:
            plan = self._filter_plan(key)
            description = self._filter_description(plan, filters)
            models = options.get('models')
            if models is not None:
                models = self._plan_closure(plan, models, self._filter_models(plan))
            if models is not None and set(models) != set(self._filter_models(plan)):
                description = _('%(filters)s; only: %(models)s', filters=description, models=', '.join(
                    self.env['ir.model']._get(name).name or name for name in models
                ))
            return self._run_selections(
                key, self._restrict_selection(plan, self._filtered_selection(plan, filters), models),
                list(options.get('links') or []), description,
            )
        if key == 'all':
            keys = REMOVE_ALL_ORDER
            if options.get('keys') is not None:
                keys = [plan_key for plan_key in REMOVE_ALL_ORDER if plan_key in options['keys']]
            return self._run_cleanup(keys)
        plan = CLEANUP_PLANS[key]
        plan_models = self._plan_models(key)
        optional = set(plan.get('optional_models', []))
        chosen = options['models'] if options.get('models') is not None else [
            model_name for model_name in plan_models if model_name not in optional
        ]
        models = self._plan_closure(plan, chosen, plan_models)
        conditions = self._required_conditions(set(chosen), models, plan_models)
        conditions.update(self._dependent_conditions(plan, models))
        return self._run_cleanup(
            [key],
            only_models={key: models} if set(models) != set(plan_models) else None,
            conditions={key: conditions} if conditions else None,
        )

    def _run_summary(self, key, filters, options):
        """Human readable description of ``run_cleanup(key, filters, options)``
        (``filters`` may hold ``older_than_days`` instead of dates)."""
        _ = self.env._
        options = options or {}
        if key == 'all':
            lines = [_('Delete All Transactional Data')]
            if options.get('keys') is not None:
                lines.append(_('Only: %s', ', '.join(
                    CLEANUP_PLANS[plan_key]['label'] for plan_key in options['keys'] if plan_key in CLEANUP_PLANS
                )))
            return '\n'.join(lines)
        plan = CLEANUP_PLANS.get(key)
        if not plan:
            return key
        lines = [plan['label']]
        if filters is not None:
            if not plan.get('filter') or self._table_model(plan['filter']['model']) is None:
                return '\n'.join(lines + [_('(app not installed)')])
            older_than_days = filters.get('older_than_days')
            dates = {'date_from': False, 'date_to': False} if older_than_days else {}
            try:
                description = self._filter_description(plan, {**filters, **dates})
            except UserError as e:
                description = str(e)
            if older_than_days:
                older = _('older than %s days', older_than_days)
                description = older if description == _('no filter') else f'{older}; {description}'

            lines.append(_('Filters: %s', description))
            if options.get('models') is not None:
                lines.append(_('Only tables: %s', ', '.join(
                    self.env['ir.model']._get(name).name or name for name in options['models']
                )))
            links = [LINK_LABELS[link] for link in options.get('links') or [] if link in LINK_LABELS]
            if links:
                lines.append(_('Also: %s', ', '.join(links)))
        elif options.get('models') is not None:
            lines.append(_('Only tables: %s', ', '.join(
                self.env['ir.model']._get(name).name or name for name in options['models']
            )))
        else:
            lines.append(_('Everything'))
        return '\n'.join(lines)

    @api.model
    def run_cleanup(self, key, filters=None, options=None):
        """Run the cleanup ``key`` of a card, or ``'all'`` for every
        transactional cleanup, and return a summary to notify the user.

        With ``filters`` only the matching documents of ``key`` are deleted,
        with the linked documents of the ``options['links']`` cleanups.
        Otherwise ``options['models']`` limits the cleanup to some of its
        models, and for ``'all'`` ``options['keys']`` to some cleanups.
        """
        self._ensure_admin()
        return self._execute(key, filters, options)

    @api.model
    def save_preset(self, name, key, filters=None, options=None, older_than_days=0):
        """Save ``run_cleanup(key, filters, options)`` as a preset."""
        self._ensure_admin()
        if not (name or '').strip():
            raise UserError(self.env._('Give the preset a name.'))
        self._check_run(key, filters, options)
        if older_than_days and (filters is None or not CLEANUP_PLANS[key].get('filter', {}).get('date_field')):
            raise UserError(self.env._('Only a cleanup filtered with dates can delete documents older than some days.'))
        preset = self.env['data.remove.preset'].create({
            'name': name.strip(),
            'cleanup_key': key,
            'is_filtered': filters is not None,
            'filters': filters,
            'options': options or {},
            'older_than_days': int(older_than_days or 0),
        })
        return preset.id

    def _run_preview(self, key, filters, options):
        """Return ``{rows: [{label, count}], total}``: what
        ``run_cleanup(key, filters, options)`` would delete now."""
        self._check_run(key, filters, options)
        options = options or {}
        rows = []
        if filters is not None:
            plan = self._filter_plan(key)
            models = options.get('models')
            if models is not None:
                models = self._plan_closure(plan, models, self._filter_models(plan))
            selection = self._restrict_selection(plan, self._filtered_selection(plan, filters), models)
            rows += self._selection_rows(selection)['rows']
            links = self._linked_selections(plan, selection[plan['filter']['model']], list(options.get('links') or []))
            for link_selection in links.values():
                rows += self._selection_rows(link_selection)['rows']
        elif key == 'all':
            keys = REMOVE_ALL_ORDER if options.get('keys') is None else [k for k in REMOVE_ALL_ORDER if k in options['keys']]
            for plan_key in keys:
                counts = self._count_plan(CLEANUP_PLANS[plan_key], self._plan_models(plan_key))
                if counts:
                    rows.append({'model': plan_key, 'label': CLEANUP_PLANS[plan_key]['label'],
                                 'count': sum(row['count'] for row in counts)})
        else:
            plan = CLEANUP_PLANS[key]
            plan_models = self._plan_models(key)
            optional = set(plan.get('optional_models', []))
            chosen = options['models'] if options.get('models') is not None else [
                model_name for model_name in plan_models if model_name not in optional
            ]
            models = self._plan_closure(plan, chosen, plan_models)
            extra = self._required_conditions(set(chosen), models, plan_models)
            extra.update(self._dependent_conditions(plan, models))
            rows = self._count_plan(plan, models, extra)
        return {'rows': rows, 'total': sum(row['count'] for row in rows)}

    def _plan_models(self, key):
        """The installed models of the cleanup ``key``, in its order."""
        return [
            name for name in (entry if isinstance(entry, str) else entry[0] for entry in CLEANUP_PLANS[key]['models'])
            if self._table_model(name) is not None
        ]

    @api.model
    def preview_preset(self, preset_id):
        """What running the preset now would delete, for its run dialog."""
        self._ensure_admin()
        preset = self.env['data.remove.preset'].browse(int(preset_id)).exists()
        if not preset:
            raise UserError(self.env._('This preset no longer exists.'))
        return self._run_preview(preset.cleanup_key, preset._effective_filters(), preset.options or {})

    @api.model
    def run_preset(self, preset_id):
        self._ensure_admin()
        preset = self.env['data.remove.preset'].browse(int(preset_id)).exists()
        if not preset:
            raise UserError(self.env._('This preset no longer exists.'))
        return preset._run('preset')

    @api.model
    def recompute_complete_names(self):
        """Recompute the full names of product categories and stock locations."""
        self._ensure_admin()
        _ = self.env._
        done = 0
        failed = 0
        # parents sort before their children, so each child sees a fresh parent name
        targets = [('product.category', 'parent_id'), ('stock.location', 'location_id')]
        for model_name, parent_field in targets:
            if model_name not in self.env:
                continue
            try:
                records = self.env[model_name].search(
                    [(parent_field, '!=', False)], order='complete_name',
                )
                records._compute_complete_name()
                done += len(records)
            except Exception as e:
                failed += 1
                _logger.warning('Data Remove: cannot recompute names of %s: %s', model_name, e)
        return {
            'title': _('Names recomputed'),
            'message': _(
                '%(done)s name(s) recomputed, %(failed)s model(s) failed (see server log).',
                done=done, failed=failed,
            ) if failed else _('%s name(s) recomputed.', done),
            'type': 'warning' if failed else 'success',
        }
