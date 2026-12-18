import { markup, onMounted, onWillUnmount, status } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useBus, useService } from "@web/core/utils/hooks";
import { escape } from "@web/core/utils/strings";
import { Record } from "@web/model/relational_model/record";
import { getBasicEvalContext, getFieldsSpec } from "@web/model/relational_model/utils";
import { CalendarController } from "@web/views/calendar/calendar_controller";
import { FormController } from "@web/views/form/form_controller";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { ListController } from "@web/views/list/list_controller";
import { useAutoRefresh } from "./auto_refresh_service";
import {
    capitalize,
    changedFieldNames,
    describeChanges,
    diffLists,
    fetchStamps,
    joinNames,
    joinRecords,
    recordName,
    snapshotList,
    snapshotValues,
    writerLabel,
} from "./change_tracker";

/** Event sent on the model bus each time a root record gets fresh server data. */
const ROOT_LOADED = "AGBE_WEB_AUTO_REFRESH:ROOT_LOADED";
/** How many changes the green notification lists before "and N more". */
const MAX_LINES = 5;
/** The green notification stays a little longer than the Odoo default (4 s). */
const NOTIFY_DELAY = 6000;

/**
 * Notification body: bold first line (the "title"), then one line per item.
 * Odoo 19 is phasing out the notification title (it is printed inline with
 * the message), so the title is part of the message instead.
 */
function htmlMessage(title, lines) {
    const body = lines.map((line) => escape(String(line))).join("<br/>");
    return markup(`<strong>${escape(String(title))}</strong>${body ? "<br/>" + body : ""}`);
}

function limitLines(lines) {
    if (lines.length <= MAX_LINES) {
        return lines;
    }
    return [
        ...lines.slice(0, MAX_LINES),
        _t("and %(count)s more", { count: lines.length - MAX_LINES }),
    ];
}

patch(Record.prototype, {
    _setData(data, params = {}) {
        super._setData(...arguments);
        if (this.config?.isRoot && this.resId && !params.keepChanges) {
            this.model.bus.trigger(ROOT_LOADED, { record: this });
        }
    },
});

// ---------------------------------------------------------------------------
// List / Kanban
// ---------------------------------------------------------------------------

/**
 * Reload the relational model with its current config, so domain, group by,
 * sort order, open groups and pager offset are kept. In sample-data mode
 * (empty view) a normal search is done instead, so real records replace the
 * sample ones as soon as they exist. Then tell the user what changed.
 */
async function reloadMultiRecord() {
    if (this.model.useSampleModel) {
        this.env.searchModel?.search();
        return;
    }
    const before = this._autoRefresh.notifyChanges ? snapshotList(this.model.root) : null;
    await this.model.load();
    this.model.notify();
    if (before) {
        await notifyListChanges(this, before);
    }
}

async function notifyListChanges(controller, before) {
    const root = controller.model.root;
    const { updated, added, removed } = diffLists(before, snapshotList(root));
    if (!updated.length && !added.length && !removed.length) {
        return;
    }
    const changed = [...updated, ...added];
    const stamps = await fetchStamps(
        controller._autoRefreshOrm,
        root.resModel,
        changed.map((item) => item.id)
    );
    if (status(controller) !== "mounted") {
        return;
    }
    const lines = [];
    if (updated.length) {
        lines.push(_t("Updated: %(records)s", { records: joinRecords(updated) }));
    }
    if (added.length) {
        lines.push(_t("New in this view: %(records)s", { records: joinRecords(added) }));
    }
    if (removed.length) {
        lines.push(_t("No longer in this view: %(records)s", { records: joinRecords(removed) }));
    }
    const who = stamps ? joinNames(changed.map((item) => writerLabel(stamps.get(item.id)))) : "";
    const title = who ? _t("Updated by %(user)s", { user: who }) : _t("Data updated");
    controller._autoRefreshNotification.add(htmlMessage(title, lines), {
        type: "success",
        autocloseDelay: NOTIFY_DELAY,
    });
}

function hasSelection(root) {
    return Boolean(root.selection?.length || root.isDomainSelected);
}

function setupMultiRecord(controller, canRefresh) {
    controller._autoRefresh = useAutoRefresh({ canRefresh, refresh: reloadMultiRecord });
    if (controller._autoRefresh) {
        controller._autoRefreshOrm = useService("orm");
        controller._autoRefreshNotification = useService("notification");
    }
}

patch(ListController.prototype, {
    setup() {
        super.setup(...arguments);
        setupMultiRecord(this, function () {
            const root = this.model.root;
            return !root.editedRecord && !hasSelection(root);
        });
    },
});

patch(KanbanController.prototype, {
    setup() {
        super.setup(...arguments);
        setupMultiRecord(this, function () {
            const root = this.model.root;
            return !this.quickCreateState?.groupId && !hasSelection(root);
        });
    },
});

// ---------------------------------------------------------------------------
// Form
// ---------------------------------------------------------------------------

/**
 * Form view:
 * - a clean form is reloaded; the green notification lists the changed
 *   fields ("Unit Price: 50.00 → 150.00");
 * - a form with unsaved changes is never reloaded. Instead the record's
 *   write date is checked: when someone else saved it meanwhile, a sticky
 *   warning offers "Show latest" or "Keep mine and save";
 * - saving checks once more, so a change made since the last check is not
 *   overwritten without asking.
 *
 * `_arBase` remembers the record as loaded from the server (snapshot and
 * last-write stamp); it is renewed every time the root record is loaded.
 */
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        this._ar = useAutoRefresh({
            async canRefresh() {
                const root = this.model.root;
                if (!root || root.isNew || root.dirty) {
                    return false;
                }
                return !(await root.isDirty());
            },
            refresh: this._arRefresh,
            whileBusy: this._arCheckConflict,
        });
        if (!this._ar || !(this._ar.notifyChanges || this._ar.conflictAlert)) {
            return;
        }
        this._arOrm = useService("orm");
        this._arNotification = useService("notification");
        this._arDialog = useService("dialog");
        this._arBase = null;
        this._arConflict = null;
        // write date of the change the user accepted with "Keep mine and save"
        this._arForceKey = null;
        useBus(this.model.bus, ROOT_LOADED, (ev) => this._arOnLoaded(ev.detail.record));
        onMounted(() => {
            // The first load happens before the bus listener is active.
            if (this.model.root?.resId && !this._arBase) {
                this._arOnLoaded(this.model.root);
            }
        });
        onWillUnmount(() => this._arCloseConflict());
    },

    _arTracking() {
        return Boolean(this._ar && (this._ar.notifyChanges || this._ar.conflictAlert));
    },

    /** Stamp of the record: object, null if gone, undefined if not available. */
    async _arFetchStamp(record) {
        const stamps = await fetchStamps(this._arOrm, record.resModel, [record.resId]);
        return stamps ? stamps.get(record.resId) || null : undefined;
    },

    _arOnLoaded(record) {
        if (!this._arTracking()) {
            return;
        }
        this._arCloseConflict();
        const base = {
            resId: record.resId,
            snap: snapshotValues(record.data, record.fields),
        };
        base.stamp = this._arFetchStamp(record).catch(() => undefined);
        this._arBase = base;
    },

    async _arRefresh() {
        const root = this.model.root;
        if (!this._arTracking()) {
            await root.load();
            return;
        }
        const before = this._ar.notifyChanges ? snapshotValues(root.data, root.fields) : null;
        const previous = this._arBase?.resId === root.resId ? await this._arBase.stamp : undefined;
        await root.load(); // triggers _arOnLoaded
        if (!before || status(this) !== "mounted" || this.model.root !== root) {
            return;
        }
        const subFieldsOf = (name) => root.activeFields[name]?.related?.fields;
        const after = snapshotValues(root.data, root.fields);
        const changes = describeChanges(before, after, root.fields, subFieldsOf);
        if (!changes.length) {
            return;
        }
        const stamp = await this._arBase?.stamp;
        // Name the writer only when the record itself was written since the
        // last load (a line or a computed value may change without that).
        const who = stamp && previous && stamp.writeDate !== previous.writeDate ? writerLabel(stamp) : "";
        const name = recordName(root.data, root.resId);
        const title = who
            ? _t("%(record)s updated by %(user)s", { record: name, user: who })
            : _t("%(record)s updated", { record: name });
        this._arNotification.add(htmlMessage(title, limitLines(changes)), {
            type: "success",
            autocloseDelay: NOTIFY_DELAY,
        });
    },

    /** Changes saved on the server since the form was loaded. */
    async _arServerChanges(record) {
        const base = this._arBase;
        const empty = { names: [], text: [] };
        if (!base || base.resId !== record.resId) {
            return empty;
        }
        try {
            const spec = getFieldsSpec(
                record.activeFields,
                record.fields,
                getBasicEvalContext(record.config)
            );
            const [values] = await this._arOrm.silent.webRead(record.resModel, [record.resId], {
                specification: spec,
                context: record.context,
            });
            if (!values) {
                return empty;
            }
            const subFieldsOf = (name) => record.activeFields[name]?.related?.fields;
            const server = snapshotValues(values, record.fields, subFieldsOf);
            return {
                names: changedFieldNames(base.snap, server),
                text: describeChanges(base.snap, server, record.fields, subFieldsOf),
            };
        } catch {
            return empty;
        }
    },

    _arMyChangedFields(record) {
        try {
            return Object.keys(record._getChanges());
        } catch {
            return [];
        }
    },

    /** Lines explaining a conflict (who changed what, same fields). */
    async _arConflictLines(record) {
        const lines = [];
        const theirs = await this._arServerChanges(record);
        if (theirs.text.length) {
            lines.push(
                _t("Their changes: %(changes)s", { changes: limitLines(theirs.text).join("; ") })
            );
        }
        const mine = this._arMyChangedFields(record);
        const same = theirs.names
            .filter((name) => mine.includes(name))
            .map((name) => record.fields[name]?.string || name);
        if (same.length) {
            lines.push(
                _t("You changed the same field(s): %(fields)s. Saving will replace their value.", {
                    fields: same.join(", "),
                })
            );
        }
        return lines;
    },

    /** Called on a tick when the form is not refreshed (whileBusy). */
    async _arCheckConflict() {
        if (!this._ar?.conflictAlert) {
            return;
        }
        const root = this.model.root;
        const base = this._arBase;
        if (!root || root.isNew || !root.dirty || !base || base.resId !== root.resId) {
            return;
        }
        const baseStamp = await base.stamp;
        if (!baseStamp) {
            return; // model without write date, or unknown
        }
        const stamp = await this._arFetchStamp(root);
        if (stamp === undefined || (stamp && stamp.writeDate === baseStamp.writeDate)) {
            return;
        }
        const key = stamp ? stamp.writeDate : "gone";
        if (this._arConflict?.key === key || this._arBase !== base) {
            return;
        }
        await this._arShowConflict(root, stamp, key);
    },

    async _arShowConflict(record, stamp, key) {
        let title;
        let lines;
        let buttons = [];
        if (!stamp) {
            title = _t("This record was deleted, or you can no longer access it");
            lines = [_t("Your unsaved changes are still on the screen, but they cannot be saved.")];
        } else {
            title = capitalize(
                _t("%(user)s changed this record", {
                    user: writerLabel(stamp) || _t("Another user"),
                })
            );
            lines = [_t("Your unsaved changes are safe."), ...(await this._arConflictLines(record))];
            buttons = [
                { name: _t("Show latest"), onClick: () => this._arShowLatest() },
                { name: _t("Keep mine and save"), primary: true, onClick: () => this._arForceSave() },
            ];
        }
        if (status(this) !== "mounted" || this.model.root !== record || this._arConflict?.key === key) {
            return;
        }
        this._arCloseConflict();
        const close = this._arNotification.add(htmlMessage(title, lines), {
            type: "warning",
            sticky: true,
            buttons,
            className: "o_agbe_web_auto_refresh_conflict",
        });
        this._arConflict = { key, close };
    },

    _arCloseConflict() {
        if (this._arConflict) {
            this._arConflict.close();
            this._arConflict = null;
        }
    },

    /** "Show latest": drop the unsaved changes and load the saved record. */
    async _arShowLatest() {
        this._arCloseConflict();
        const root = this.model.root;
        await root.discard();
        await root.load();
    },

    /**
     * "Keep mine and save": save without asking again about the change shown
     * in the warning. If someone saved once more after the warning appeared,
     * the save check still asks (onWillSaveRecord).
     */
    async _arForceSave() {
        const key = this._arConflict?.key || null;
        this._arCloseConflict();
        this._arForceKey = key;
        try {
            await this.save();
        } finally {
            this._arForceKey = null;
        }
    },

    async discard() {
        this._arCloseConflict?.();
        return super.discard(...arguments);
    },

    /** Last check before saving: ask when the record changed on the server. */
    async onWillSaveRecord(record) {
        const result = await super.onWillSaveRecord(...arguments);
        if (
            result === false ||
            !this._ar?.conflictAlert ||
            record !== this.model.root ||
            record.isNew ||
            this._arBase?.resId !== record.resId
        ) {
            return result;
        }
        const baseStamp = await this._arBase.stamp;
        if (!baseStamp) {
            return result;
        }
        let stamp;
        try {
            stamp = await this._arFetchStamp(record);
        } catch {
            return result;
        }
        if (!stamp || stamp.writeDate === baseStamp.writeDate) {
            // Unchanged, or deleted: Odoo itself reports a deleted record.
            return result;
        }
        if (this._arForceKey && stamp.writeDate === this._arForceKey) {
            // "Keep mine and save" for exactly this change: no new save since.
            return result;
        }
        this._arCloseConflict();
        const lines = [_t("Your unsaved changes are safe."), ...(await this._arConflictLines(record))];
        return new Promise((resolve) => {
            this._arDialog.add(
                ConfirmationDialog,
                {
                    title: capitalize(
                        _t("%(user)s changed this record", {
                            user: writerLabel(stamp) || _t("Another user"),
                        })
                    ),
                    body: [...lines, "", _t("Save your version anyway?")].join("\n"),
                    confirmLabel: _t("Save mine anyway"),
                    confirm: () => resolve(true),
                    cancelLabel: _t("Show latest"),
                    cancel: () => {
                        resolve(false);
                        this._arShowLatest();
                    },
                    dismiss: () => resolve(false),
                },
                { onClose: () => resolve(false) }
            );
        });
    },
});

/**
 * Calendar: re-run the current search. The model rebuilds from the search
 * params plus its own state, which keeps the filters and the date/scale.
 * (Graph and Pivot are lazy-loaded in Odoo 19: see lazy/graph_pivot_patches.js.)
 */
patch(CalendarController.prototype, {
    setup() {
        super.setup(...arguments);
        useAutoRefresh({
            canRefresh() {
                return true;
            },
            refresh() {
                this.env.searchModel?.search();
            },
        });
    },
});
