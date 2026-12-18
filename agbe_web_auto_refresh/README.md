# Auto Refresh Views (Odoo 19)

Open screens reload their data automatically, without a full page reload.

## Settings
Settings > General Settings > **Auto Refresh**

| Setting | Default | Notes |
|---|---|---|
| Auto Refresh Views | On | Global, for all internal users |
| Refresh Interval | 30 s | `0` or `>= 5`. `0` = refresh when coming back to the tab, poll every 5 s while visible |
| Apply To | All models | All models / Selected models only / All except selected models |
| Models | – | Used by the two other Apply To choices; required for "Selected models only" |
| Change Notifications | On | Green notification after a refresh that brought changes (list, kanban, form): what changed and who saved it |
| Edit Conflict Alert | On | Warn a user editing a form when someone else saves it ("Show latest" / "Keep mine and save"); ask again before saving |

Stored in system parameters `agbe_web_auto_refresh.enabled`, `agbe_web_auto_refresh.interval`,
`agbe_web_auto_refresh.model_scope` (`all`/`selected`/`except`) and `agbe_web_auto_refresh.models`
(comma-separated technical names), `agbe_web_auto_refresh.notify_changes`,
`agbe_web_auto_refresh.conflict_alert`. A view counts by its model: a report such as
Sales > Reporting > Sales is `sale.report`, not `sale.order`.
Users get a changed setting on their next page load. Uninstalling removes all
`agbe_web_auto_refresh.*` system parameters (uninstall hook).

## Behaviour
- **Soft refresh** of the current view only: filters, group by, sort, open groups,
  pager page, calendar date/scale, graph type and pivot layout are kept.
- Views: Form, List, Kanban, Calendar, Graph, Pivot (main action views, not dialogs).
  Views of a model excluded by Apply To are not registered at all (no requests).
- **Skipped** when: the tab is hidden; a form has unsaved changes or is a new record;
  a list line is being edited; kanban quick-create is open; records are selected;
  a dialog, dropdown/popover or drag-and-drop is active; the cursor is in an input
  (except the search bar).
- **Hidden tab**: on return, refreshes immediately if it was hidden for at least one
  interval, then restarts the timer.
- **Change notification**: only stored fields shown in the view are compared (values
  computed at every read, like a sale order's Expected Date, are ignored). "by X" is the
  record's last writer (`write_uid`).
- **Edit conflict**: a dirty form is not reloaded; each tick reads `write_date`/`write_uid`
  and warns when someone else saved. Saving checks again (`onWillSaveRecord`).
- Polling, not real-time: changes appear within one interval.

## Tests
```
./venv/bin/python odoo-bin -c odoo.conf --addons-path=addons,odoo_apps/agbe_web_auto_refresh-19.0.1.0.0 \
    -d <db> -i agbe_web_auto_refresh --test-tags /agbe_web_auto_refresh --stop-after-init
```
