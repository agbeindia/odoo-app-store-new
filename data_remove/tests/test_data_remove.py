from datetime import timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.data_remove.models.data_remove import CLEANUP_PLANS, DASHBOARD_GROUPS, REMOVE_ALL_ORDER


@tagged('post_install', '-at_install')
class TestDataRemove(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tool = cls.env['data.remove']

    def test_plans_consistent(self):
        """Every cleanup has a dashboard card and every card a cleanup."""
        card_keys = [key for __, keys in DASHBOARD_GROUPS for key in keys]
        self.assertCountEqual(card_keys, list(CLEANUP_PLANS))
        self.assertTrue(set(REMOVE_ALL_ORDER) <= set(CLEANUP_PLANS))
        for key, plan in CLEANUP_PLANS.items():
            for name in ('label', 'icon', 'description', 'models'):
                self.assertIn(name, plan, f"cleanup {key} has no {name}")

    def test_dashboard_data(self):
        partner = self.env['res.partner'].create({'name': 'Test partner'})
        partner.message_post(body='Test message')
        data = self.tool.get_dashboard_data()
        cards = {card['key']: card for group in data['groups'] for card in group['cards']}
        # mail is a dependency of web, so the chatter card is always shown
        message_card = cards['message']
        self.assertEqual(message_card['total'], sum(row['count'] for row in message_card['rows']))
        self.assertGreaterEqual(message_card['total'], 1)
        self.assertEqual(
            data['remove_all_total'],
            sum(card['total'] for card in cards.values() if card['in_remove_all']),
        )
        self.assertEqual(data['hidden'], len(CLEANUP_PLANS) - len(cards))

    def test_admin_only(self):
        user = new_test_user(self.env, login='data_remove_user', groups='base.group_user')
        tool = self.tool.with_user(user)
        with self.assertRaises(AccessError):
            tool.get_dashboard_data()
        with self.assertRaises(AccessError):
            tool.run_cleanup('message')

    def test_unknown_cleanup(self):
        with self.assertRaises(UserError):
            self.tool.run_cleanup('not_a_cleanup')

    def test_filter_preview(self):
        partner = self.env['res.partner'].create({'name': 'Filter partner'})
        old_message = partner.message_post(body='old message')
        new_message = partner.message_post(body='new message')
        old_message.date = '2001-06-15 12:00:00'
        new_message.date = '2030-06-15 12:00:00'

        def preview(filters):
            result = self.tool.preview_cleanup('message', filters)
            ids = self.tool._filtered_selection(CLEANUP_PLANS['message'], filters)['mail.message']
            self.assertEqual(result['total'], len(ids))
            return set(ids)

        older = preview({'date_to': '2001-06-15'})
        self.assertIn(old_message.id, older)
        self.assertNotIn(new_message.id, older)
        newer = preview({'date_from': '2030-06-15'})
        self.assertIn(new_message.id, newer)
        self.assertNotIn(old_message.id, newer)
        self.assertTrue({old_message.id, new_message.id} <= preview({}))
        discuss = self.tool._filtered_selection(CLEANUP_PLANS['discuss'], {})['mail.message']
        self.assertNotIn(old_message.id, discuss)

    def test_filter_extras(self):
        """Choices and active filters are only accepted where they exist."""
        info = self.tool._filter_info(CLEANUP_PLANS['message'])
        self.assertTrue(info['date_label'])
        self.assertEqual(info['choices'], [])
        self.assertFalse(info['has_active'])
        self.assertEqual(info['search_groups'], [])  # messages do not offer the list view filters
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'search_filters': ['needaction']})
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'choices': {'model': ['res.partner']}})
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'active': 'archived'})

    def test_filter_validation(self):
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'date_from': '2025-05-01', 'date_to': '2025-01-01'})
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'date_from': 'not a date'})
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('message', {'states': ['done']})  # messages have no status
        with self.assertRaises(UserError):
            self.tool.preview_cleanup('discuss_unknown', {})


    def test_records_action(self):
        action = self.tool.get_records_action('message', {'date_to': '2001-06-15'})
        self.assertEqual(action['res_model'], 'mail.message')
        self.assertIn(('model', '!=', 'discuss.channel'), action['domain'])
        self.assertTrue(any(term[0] == 'date' and term[1] == '<' for term in action['domain'] if isinstance(term, tuple)))

    def test_record_actions_sync(self):
        """Messages get no list action (a message list mixes chatter and
        Discuss), and syncing twice creates no duplicate."""
        self.assertNotIn('mail.message', self.tool._record_action_models())
        self.tool._sync_record_actions()
        actions = self.env['ir.actions.server'].search([('name', '=', 'Delete permanently')])
        self.tool._sync_record_actions()
        self.assertEqual(
            self.env['ir.actions.server'].search_count([('name', '=', 'Delete permanently')]),
            len(actions),
        )
        self.assertCountEqual(actions.binding_model_id.mapped('model'), list(self.tool._record_action_models()))

    def test_records_wizard_unsupported_model(self):
        partner = self.env['res.partner'].create({'name': 'Wizard partner'})
        with self.assertRaises(UserError):
            self.env['data.remove.records'].action_open(partner)


    def test_plan_tables(self):
        rows = self.tool.get_plan_tables('message')
        self.assertEqual([row['model'] for row in rows], ['mail.message', 'mail.followers', 'mail.activity'])
        with self.assertRaises(UserError):
            self.tool.get_plan_tables('not_a_cleanup')

    def test_options_validation(self):
        """Invalid options are refused before anything is deleted."""
        with self.assertRaises(UserError):
            self.tool.run_cleanup('message', options={'models': ['res.partner']})
        with self.assertRaises(UserError):
            self.tool.run_cleanup('all', options={'keys': ['product']})
        with self.assertRaises(UserError):
            self.tool.run_cleanup('message', filters={}, options={'links': ['account']})

    def test_model_lists_and_choice(self):
        # a list per table of a card, with the records its count shows
        result = self.tool.get_model_records_action('message', 'mail.message')
        action = result['action']
        self.assertEqual(action['res_model'], 'mail.message')
        self.assertEqual(result['visibility']['visible'] + result['visibility']['hidden'], result['visibility']['total'])
        row = next(row for row in self.tool._count_plan(CLEANUP_PLANS['message']) if row['model'] == 'mail.message')
        self.assertEqual(self.env['mail.message'].search_count(action['domain']), row['count'])
        with self.assertRaises(UserError):
            self.tool.get_model_records_action('message', 'res.partner')
        # a filtered cleanup always deletes its filtered model
        self.assertEqual(self.tool._filter_models(CLEANUP_PLANS['message']), ['mail.message'])
        with self.assertRaises(UserError):
            self.tool.run_cleanup('message', filters={}, options={'models': []})
        with self.assertRaises(UserError):
            self.tool.run_cleanup('message', filters={}, options={'models': ['mail.message', 'res.partner']})

    def test_required_models(self):
        """Bank accounts are deleted with their partner (on delete cascade):
        choosing the partners also chooses them, not the other way round."""
        requirements = self.tool._model_requirements(['res.partner', 'res.partner.bank'])
        self.assertIn('res.partner', requirements.get('res.partner.bank', []))
        self.assertEqual(
            self.tool._with_required_models(['res.partner'], ['res.partner', 'res.partner.bank']),
            ['res.partner', 'res.partner.bank'],
        )
        self.assertEqual(
            self.tool._with_required_models(['res.partner.bank'], ['res.partner', 'res.partner.bank']),
            ['res.partner.bank'],
        )
        # a table added only because it is required: only its linked records
        conditions = self.tool._required_conditions(
            {'res.partner'}, ['res.partner', 'res.partner.bank'], ['res.partner', 'res.partner.bank'],
        )
        self.assertEqual(list(conditions), ['res.partner.bank'])
        self.assertIn('IS NOT NULL', conditions['res.partner.bank'].code)

    def test_links(self):
        self.assertTrue(self.tool._path_exists('res.partner', 'parent_id.country_id'))
        self.assertFalse(self.tool._path_exists('res.partner', 'parent_id.no_such_field'))
        self.assertEqual(self.tool._link_info(CLEANUP_PLANS['message']), [])
        for key, plan in CLEANUP_PLANS.items():
            for link_key in plan.get('filter', {}).get('links', {}):
                self.assertIn('filter', CLEANUP_PLANS[link_key], f'{key} links to {link_key}, which has no filter')


    def test_presets(self):
        Preset = self.env['data.remove.preset']
        preset = Preset.browse(self.tool.save_preset('Old messages', 'message', {}, {}, 30))
        self.assertTrue(preset.is_filtered)
        self.assertIn('30', preset.summary)
        filters = preset._effective_filters()
        self.assertFalse(filters['date_from'])
        self.assertTrue(filters['date_to'])
        unfiltered = Preset.browse(self.tool.save_preset('Chatter', 'message', None, {'models': ['mail.activity']}))
        self.assertFalse(unfiltered.is_filtered)
        self.assertIsNone(unfiltered._effective_filters())
        with self.assertRaises(UserError):
            self.tool.save_preset(' ', 'message', {})
        with self.assertRaises(UserError):
            self.tool.save_preset('Bad', 'message', None, {}, 10)  # "older than" needs filters
        with self.assertRaises(UserError):
            self.tool.save_preset('Bad', 'message', None, {'models': ['res.partner']})
        names = [entry['name'] for entry in self.tool.get_dashboard_data()['presets']]
        self.assertIn('Old messages', names)

    def test_preset_preview(self):
        partner = self.env['res.partner'].create({'name': 'Preview partner'})
        partner.message_post(body='old message').date = '2001-06-15 12:00:00'
        preset_id = self.tool.save_preset('Old messages', 'message', {'date_to': '2001-12-31'}, {})
        preview = self.tool.preview_preset(preset_id)
        self.assertGreaterEqual(preview['total'], 1)
        self.assertEqual(preview['total'], sum(row['count'] for row in preview['rows']))
        tables = self.tool.preview_preset(self.tool.save_preset('Activities', 'message', None, {'models': ['mail.activity']}))
        self.assertEqual([row['model'] for row in tables['rows']], ['mail.activity'])

    def test_preset_schedule(self):
        preset = self.env['data.remove.preset'].browse(
            self.tool.save_preset('Weekly', 'message', {}, {}, 7)
        )
        self.assertFalse(preset.next_run)
        preset.write({'scheduled': True, 'interval_number': 2, 'interval_type': 'weeks'})
        self.assertTrue(preset.next_run)
        start = preset.next_run
        self.assertEqual(preset._next_date(start) - start, timedelta(weeks=2))


@tagged('post_install', '-at_install')
class TestDataRemoveDashboard(HttpCase):

    def test_dashboard_renders(self):
        action = self.env.ref('data_remove.data_remove_dashboard_action')
        self.browser_js(
            f'/odoo/action-{action.id}',
            """
            const cards = document.querySelectorAll('.o_data_remove_card');
            if (!cards.length) {
                console.error('no dashboard card rendered');
            } else {
                console.log('test successful');
            }
            """,
            ready="!!document.querySelector('.o_data_remove_card')",
            login='admin',
        )
