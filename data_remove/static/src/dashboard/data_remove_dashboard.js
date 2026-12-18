import { Component, markup, onWillStart, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { formatInteger } from "@web/views/fields/formatters";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const MODEL = "data.remove";

export class LastResultDialog extends Component {
    static template = "data_remove.LastResultDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        lastRun: { type: String, optional: true },
        lastResult: String,
    };
}

/**
 * Close ``checked`` (a Set of keys) over ``requires`` ({child: [parents]}):
 * a child must be deleted with any of its checked parents.
 */
function withRequired(checked, requires) {
    const result = new Set(checked);
    let changed = true;
    while (changed) {
        changed = false;
        for (const [child, parents] of Object.entries(requires || {})) {
            if (!result.has(child) && parents.some((parent) => result.has(parent))) {
                result.add(child);
                changed = true;
            }
        }
    }
    return result;
}

/** Confirm running a preset, with what it deletes right now. */
export class RunPresetDialog extends Component {
    static template = "data_remove.RunPresetDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        preset: Object,
        formatDate: Function,
        relativeDate: Function,
        onRun: Function, // async () => void
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ preview: null, loading: true });
        onWillStart(async () => {
            try {
                this.state.preview = await this.orm.call(MODEL, "preview_preset", [this.props.preset.id]);
            } finally {
                this.state.loading = false;
            }
        });
    }

    formatCount(value) {
        return formatInteger(value);
    }

    share(row) {
        const total = this.state.preview?.total;
        return total && row.count ? Math.max(2, Math.round((row.count / total) * 100)) : 0;
    }

    onRun() {
        this.props.onRun();
        this.props.close();
    }
}

/** Name a cleanup to save it as a preset. */
export class SavePresetDialog extends Component {
    static template = "data_remove.SavePresetDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        defaultName: String,
        withDateRule: Boolean, // filtered cleanup: fixed dates or "older than N days"
        suggestedDays: { type: Number, optional: true },
        onSave: Function, // async (name, olderThanDays) => void
    };

    setup() {
        this.state = useState({
            name: this.props.defaultName,
            dateRule: this.props.suggestedDays ? "older" : "fixed",
            days: this.props.suggestedDays || 30,
            saving: false,
        });
    }

    get canSave() {
        const { name, dateRule, days } = this.state;
        return !this.state.saving && name.trim() && (dateRule === "fixed" || days >= 1);
    }

    async onSave() {
        if (!this.canSave) {
            return;
        }
        this.state.saving = true;
        try {
            const days = this.props.withDateRule && this.state.dateRule === "older" ? this.state.days : 0;
            await this.props.onSave(this.state.name.trim(), days);
            this.props.close();
        } finally {
            this.state.saving = false;
        }
    }
}

/**
 * Choose what to delete from a list of items (the tables of a cleanup, or the
 * cleanups of "Delete All"), all selected at first.
 */
export class ChecklistDialog extends Component {
    static template = "data_remove.ChecklistDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        title: String,
        intro: String,
        notes: { type: Array, optional: true },
        loadItems: Function, // async () => [{ key, label, count, requiredBy?, linkedCount?, optional? }]
        onConfirm: Function, // (selectedKeys, allSelected) => void
        onSavePreset: { type: Function, optional: true }, // (selectedKeys, allSelected) => void
        icon: { type: String, optional: true },
        accent: { type: String, optional: true }, // color of the card's section
    };

    setup() {
        this.state = useState({ items: [], selected: [], loading: true });
        onWillStart(async () => {
            this.state.items = await this.props.loadItems();
            // optional items (e.g. delivery methods) are only deleted when checked
            this.state.selected = this.state.items.filter((item) => !item.optional).map((item) => item.key);
            this.state.loading = false;
        });
    }

    /** Selected keys, with the items that must be deleted with them. */
    get effective() {
        const requires = {};
        for (const item of this.state.items) {
            if (item.requiredBy?.length) {
                requires[item.key] = item.requiredBy;
            }
        }
        return withRequired(this.state.selected, requires);
    }

    isChecked(item) {
        return this.effective.has(item.key);
    }

    get dialogClass() {
        return `o_data_remove o_data_remove_dialog o_data_remove_accent_${this.props.accent || "blue"}`;
    }

    /** Width (%) of an item's bar: its part of the records to delete. */
    share(item) {
        const total = this.total;
        return total && this.isChecked(item) && this.itemCount(item)
            ? Math.max(2, Math.round((this.itemCount(item) / total) * 100))
            : 0;
    }

    /** Labels of the selected items ``item`` must be deleted with, if any. */
    lockedBy(item) {
        const effective = this.effective;
        return this.state.items
            .filter((other) => (item.requiredBy || []).includes(other.key) && effective.has(other.key))
            .map((other) => other.label);
    }

    lockTitle(item) {
        return _t("Deleted with: %s", this.lockedBy(item).join(", "));
    }

    /** Locked and not chosen: only its records linked to the deleted ones go. */
    isPartial(item) {
        return this.lockedBy(item).length > 0 && !this.state.selected.includes(item.key);
    }

    itemCount(item) {
        return this.isPartial(item) ? (item.linkedCount ?? item.count) : item.count;
    }

    /** Switch a locked item between "all of its records" and "only the linked ones". */
    togglePartial(item) {
        const index = this.state.selected.indexOf(item.key);
        if (index >= 0) {
            this.state.selected.splice(index, 1);
        } else {
            this.state.selected.push(item.key);
        }
    }

    get total() {
        const effective = this.effective;
        return this.state.items
            .filter((item) => effective.has(item.key))
            .reduce((sum, item) => sum + this.itemCount(item), 0);
    }

    formatCount(value) {
        return formatInteger(value);
    }

    toggle(key) {
        const item = this.state.items.find((item) => item.key === key);
        if (item && this.lockedBy(item).length) {
            return;
        }
        const index = this.state.selected.indexOf(key);
        if (index >= 0) {
            this.state.selected.splice(index, 1);
        } else {
            this.state.selected.push(key);
        }
    }

    selectAll(all) {
        this.state.selected = all ? this.state.items.map((item) => item.key) : [];
    }

    /** The keys chosen by the user (the server adds the required ones). */
    get selectedKeys() {
        return this.state.items.map((item) => item.key).filter((key) => this.state.selected.includes(key));
    }

    onConfirm() {
        const selected = this.selectedKeys;
        this.props.onConfirm(selected, selected.length === this.state.items.length);
        this.props.close();
    }

    onSavePreset() {
        const selected = this.selectedKeys;
        this.props.onSavePreset(selected, selected.length === this.state.items.length);
    }
}

function escapeHtml(text) {
    return String(text)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;");
}

/** Format a Date as YYYY-MM-DD in the browser's timezone. */
function isoDay(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function daysAgo(days) {
    const date = new Date();
    date.setDate(date.getDate() - days);
    return isoDay(date);
}

export class FilterDialog extends Component {
    static template = "data_remove.FilterDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        card: Object,
        companies: Array,
        onDelete: Function,
        onSavePreset: Function, // (filters, options, suggestedDays) => void
        onViewModel: Function, // (model, filters, linkKey) => void
        accent: { type: String, optional: true }, // color of the card's section
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            dateFrom: "",
            dateTo: "",
            companyIds: [],
            states: [],
            choices: {}, // {field: [values]} of the extra filters of the card
            searchFilters: [], // names of the chosen filters of the list view
            active: false, // false, "active" or "archived"
            links: [],
            // unchecked tables of the filtered cleanup: the optional ones at first
            excludedModels: [...(this.props.card.filter.optional_models || [])],
            preview: null,
            loading: false,
        });
        this.previewSeq = 0;
        this.debouncedPreview = useDebounced(() => this.loadPreview(), 300);
        this.presets = [
            { label: _t("Older than 30 days"), from: "", to: () => daysAgo(31), days: 30 },
            { label: _t("Older than 90 days"), from: "", to: () => daysAgo(91), days: 90 },
            { label: _t("Older than 1 year"), from: "", to: () => daysAgo(366), days: 365 },
            { label: _t("Last 30 days"), from: () => daysAgo(30), to: () => isoDay(new Date()) },
        ];
        onWillStart(() => this.loadPreview());
    }

    get filter() {
        return this.props.card.filter;
    }

    listTitle(label) {
        return _t("Open the list: %s", label);
    }

    get dialogClass() {
        return `o_data_remove o_data_remove_dialog o_data_remove_accent_${this.props.accent || "blue"}`;
    }

    get activeFilterCount() {
        const { dateFrom, dateTo, companyIds, states, links, active, searchFilters } = this.state;
        const excluded = "models" in this.options;
        const choices = Object.values(this.state.choices).some((values) => values.length);
        return [
            dateFrom || dateTo,
            searchFilters.length,
            companyIds.length,
            states.length,
            choices,
            active,
            links.length,
            excluded,
        ].filter(Boolean).length;
    }

    isPresetActive(preset) {
        return (
            this.state.dateFrom === (preset.from ? preset.from() : "") &&
            this.state.dateTo === (preset.to ? preset.to() : "")
        );
    }

    /** Width (%) of a table's bar in the preview: its part of ``total``. */
    share(row, total) {
        return total && row.count ? Math.max(2, Math.round((row.count / total) * 100)) : 0;
    }

    formatCount(value) {
        return formatInteger(value);
    }

    get showCompanies() {
        return this.filter.has_company && this.props.companies.length > 1;
    }

    get dateError() {
        const { dateFrom, dateTo } = this.state;
        return dateFrom && dateTo && dateFrom > dateTo
            ? _t("The start date must be before the end date.")
            : "";
    }

    get filters() {
        return {
            date_from: this.state.dateFrom || false,
            date_to: this.state.dateTo || false,
            company_ids: this.state.companyIds,
            states: this.state.states,
            choices: Object.fromEntries(Object.entries(this.state.choices).filter(([, values]) => values.length)),
            active: this.state.active,
            search_filters: this.state.searchFilters,
        };
    }

    choiceValues(field) {
        return this.state.choices[field] || [];
    }

    toggleChoice(field, value) {
        if (!this.state.choices[field]) {
            this.state.choices[field] = [];
        }
        this.toggle(this.state.choices[field], value);
    }

    setActive(value) {
        this.state.active = value;
        this.onChange();
    }

    get checkedLinks() {
        return (this.state.preview?.links || []).filter((link) => this.state.links.includes(link.key));
    }

    get mainTotal() {
        return (this.state.preview?.rows || [])
            .filter((row) => this.isModelChecked(row.model))
            .reduce((sum, row) => sum + row.count, 0);
    }

    get total() {
        return this.state.preview ? this.mainTotal + this.checkedLinks.reduce((sum, link) => sum + link.total, 0) : 0;
    }

    /** The filtered model itself is always deleted; the others can be unchecked. */
    isRootModel(model) {
        return model === this.filter.model;
    }

    isOptionalModel(model) {
        return (this.filter.optional_models || []).includes(model);
    }

    /** Checked tables, with the ones that must be deleted with them. */
    get checkedModels() {
        const rows = this.state.preview?.rows || [];
        const checked = rows
            .map((row) => row.model)
            .filter((model) => this.isRootModel(model) || !this.state.excludedModels.includes(model));
        return withRequired(checked, this.state.preview?.requires);
    }

    isModelChecked(model) {
        return this.isRootModel(model) || this.checkedModels.has(model);
    }

    /** Labels of the checked tables ``model`` must be deleted with, if any. */
    lockedBy(model) {
        const checked = this.checkedModels;
        const parents = (this.state.preview?.requires || {})[model] || [];
        return (this.state.preview?.rows || [])
            .filter((row) => parents.includes(row.model) && checked.has(row.model))
            .map((row) => row.label);
    }

    isModelLocked(model) {
        return this.isRootModel(model) || this.lockedBy(model).length > 0;
    }

    lockTitle(model) {
        return this.isRootModel(model)
            ? _t("The filtered documents are always deleted")
            : _t("Deleted with: %s (they cannot exist without them)", this.lockedBy(model).join(", "));
    }

    toggleModel(model) {
        if (this.isModelLocked(model)) {
            return;
        }
        const index = this.state.excludedModels.indexOf(model);
        if (index >= 0) {
            this.state.excludedModels.splice(index, 1);
        } else {
            this.state.excludedModels.push(model);
        }
    }

    /** run_cleanup options: linked documents and, when some are unchecked, the tables. */
    get options() {
        const options = { links: [...this.state.links] };
        const rows = this.state.preview?.rows || [];
        const checked = this.checkedModels;
        const changed = (row) =>
            !this.isRootModel(row.model) && checked.has(row.model) === this.isOptionalModel(row.model);
        if (rows.some(changed)) {
            options.models = rows.map((row) => row.model).filter((model) => this.isModelChecked(model));
        }
        return options;
    }

    viewModel(model, linkKey = false) {
        this.props.onViewModel(model, this.filters, linkKey);
        this.props.close();
    }

    linkTotal(key) {
        const link = (this.state.preview?.links || []).find((link) => link.key === key);
        return link ? link.total : 0;
    }

    toggleLink(key) {
        const index = this.state.links.indexOf(key);
        if (index >= 0) {
            this.state.links.splice(index, 1);
        } else {
            this.state.links.push(key);
        }
    }

    get canDelete() {
        return !this.state.loading && !this.dateError && this.total > 0;
    }

    async loadPreview() {
        if (this.dateError) {
            this.previewSeq++; // ignore a preview still on its way
            this.state.preview = null;
            this.state.loading = false;
            return;
        }
        const seq = ++this.previewSeq;
        this.state.loading = true;
        try {
            const preview = await this.orm.call(MODEL, "preview_cleanup", [
                this.props.card.key,
                this.filters,
            ]);
            if (seq === this.previewSeq) {
                this.state.preview = preview;
            }
        } finally {
            if (seq === this.previewSeq) {
                this.state.loading = false;
            }
        }
    }

    onChange() {
        this.state.loading = true;
        this.debouncedPreview();
    }

    applyPreset(preset) {
        this.state.dateFrom = preset.from ? preset.from() : "";
        this.state.dateTo = preset.to ? preset.to() : "";
        this.relativeDays = preset.days || 0;
        this.relativeDates = [this.state.dateFrom, this.state.dateTo];
        this.onChange();
    }

    onSavePreset() {
        // suggest "older than N days" when the dates come from such a button
        const unchanged =
            this.relativeDates?.[0] === this.state.dateFrom && this.relativeDates?.[1] === this.state.dateTo;
        this.props.onSavePreset(this.filters, this.options, unchanged ? this.relativeDays : 0);
    }

    clearFilters() {
        Object.assign(this.state, {
            dateFrom: "",
            dateTo: "",
            companyIds: [],
            states: [],
            choices: {},
            active: false,
            searchFilters: [],
            links: [],
            excludedModels: [...(this.filter.optional_models || [])],
        });
        this.onChange();
    }

    toggle(list, value) {
        const index = list.indexOf(value);
        if (index >= 0) {
            list.splice(index, 1);
        } else {
            list.push(value);
        }
        this.onChange();
    }

    onDelete() {
        const rows = this.state.preview.rows.filter((row) => this.isModelChecked(row.model));
        this.props.onDelete(this.filters, this.options, rows, this.checkedLinks, this.total);
        this.props.close();
    }

}

export class DataRemoveDashboard extends Component {
    static template = "data_remove.Dashboard";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.state = useState({
            data: null,
            loading: false,
            busyKey: false, // cleanup being run, "all" for Delete All
            showWarning: false,
            search: "",
            hideClean: false,
        });
        onWillStart(() => this.load());
    }

    // ------------------------------------------------------------------
    // Data
    // ------------------------------------------------------------------

    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call(MODEL, "get_dashboard_data", []);
        } finally {
            this.state.loading = false;
        }
    }

    /** Groups with the cards matching the search and the "hide clean" toggle. */
    get visibleGroups() {
        const search = this.state.search.trim().toLowerCase();
        const matches = (card) =>
            !search ||
            [card.label, card.description, ...card.rows.map((row) => row.label)].some((text) =>
                (text || "").toLowerCase().includes(search)
            );
        return this.state.data.groups
            .map((group) => {
                const cards = group.cards.filter((card) => matches(card) && !(this.state.hideClean && !card.total));
                return { ...group, cards, hiddenCount: group.cards.length - cards.length };
            })
            .filter((group) => group.cards.length);
    }

    clearSearch() {
        this.state.search = "";
        this.state.hideClean = false;
    }

    scrollToSection(key) {
        document.getElementById(`data_remove_section_${key}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    get cards() {
        return this.state.data.groups.flatMap((group) => group.cards);
    }

    get stats() {
        const total = (key) =>
            this.state.data.groups
                .filter((group) => group.key === key)
                .flatMap((group) => group.cards)
                .reduce((sum, card) => sum + card.total, 0);
        return [
            { label: _t("Transactional records"), value: total("transactional"), icon: "fa-exchange", accent: "blue" },
            { label: _t("Master data records"), value: total("master"), icon: "fa-database", accent: "orange" },
            { label: _t("Messages"), value: total("communication"), icon: "fa-comments-o", accent: "aqua" },
            {
                label: _t("Clean categories"),
                value: `${this.cards.filter((card) => !card.total).length} / ${this.cards.length}`,
                icon: "fa-check-circle-o",
                accent: "success",
            },
        ];
    }

    /** Group hues: the first three slots of the validated categorical palette. */
    groupAccent(group) {
        return { transactional: "blue", master: "orange", communication: "aqua" }[group.key] || "blue";
    }

    cardAccent(card) {
        const group = this.state.data.groups.find((group) => group.cards.some((other) => other.key === card.key));
        return group ? this.groupAccent(group) : "blue";
    }

    listTitle(label) {
        return _t("Open the list: %s", label);
    }

    groupTotal(group) {
        return group.cards.reduce((sum, card) => sum + card.total, 0);
    }

    /** Width (%) of a table's bar: its part of the card total, visible when not empty. */
    share(card, row) {
        if (!card.total || !row.count) {
            return 0;
        }
        return Math.max(2, Math.round((row.count / card.total) * 100));
    }

    rowTitle(card, row) {
        const percent = card.total ? Math.round((row.count / card.total) * 100) : 0;
        return `${row.label}: ${formatInteger(row.count)} (${percent}%)`;
    }

    get lastRun() {
        const lastRun = this.state.data.last_run;
        return lastRun ? formatDateTime(deserializeDateTime(lastRun)) : "";
    }

    formatCount(value) {
        return typeof value === "number" ? formatInteger(value) : value;
    }

    // ------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------

    onDelete(card) {
        this.dialog.add(ChecklistDialog, {
            title: _t("Delete %s", card.label),
            icon: card.icon,
            accent: this.cardAccent(card),
            intro: _t("Choose the tables to empty, in all companies."),
            notes: [
                _t("Tables that cannot exist without a checked table are checked with it (🔒)."),
                _t("Records still used by data you keep are not deleted."),
                _t("Document numbering restarts only when every table is emptied."),
            ],
            loadItems: async () => {
                const rows = await this.orm.call(MODEL, "get_plan_tables", [card.key]);
                return rows.map((row) => ({
                    key: row.model,
                    label: row.label,
                    count: row.count,
                    requiredBy: row.required_by,
                    linkedCount: row.linked_count,
                    optional: row.optional,
                }));
            },
            onConfirm: (models, all) => {
                this.run(card.key, all ? {} : { options: { models } });
            },
            onSavePreset: (models, all) =>
                this.savePreset({
                    defaultName: card.label,
                    withDateRule: false,
                    key: card.key,
                    options: all ? {} : { models },
                }),
        });
    }

    onDeleteAll() {
        this.dialog.add(ChecklistDialog, {
            title: _t("Delete All Transactional Data"),
            icon: "fa-trash-o",
            accent: "blue",
            intro: _t("Choose the categories to delete, in all companies."),
            notes: [
                _t("Products, attributes, bills of materials and Discuss messages are kept."),
                _t("Take a database backup first. There is no undo."),
            ],
            loadItems: async () =>
                this.cards
                    .filter((card) => card.in_remove_all)
                    .map((card) => ({ key: card.key, label: card.label, count: card.total })),
            onConfirm: (keys, all) => {
                this.run("all", all ? {} : { options: { keys } });
            },
            onSavePreset: (keys, all) =>
                this.savePreset({
                    defaultName: _t("Delete All Transactional Data"),
                    withDateRule: false,
                    key: "all",
                    options: all ? {} : { keys },
                }),
        });
    }

    // ------------------------------------------------------------------
    // Presets and history
    // ------------------------------------------------------------------

    formatDate(value) {
        return value ? formatDateTime(deserializeDateTime(value)) : "";
    }

    /** "2 hours ago", "in 3 days"... (the exact date is in the tooltip). */
    relativeDate(value) {
        return value ? deserializeDateTime(value).toRelative() : "";
    }

    savePreset({ defaultName, withDateRule, suggestedDays, key, filters = null, options = {} }) {
        this.dialog.add(SavePresetDialog, {
            defaultName,
            withDateRule,
            suggestedDays,
            onSave: async (name, olderThanDays) => {
                await this.orm.call(MODEL, "save_preset", [name, key], {
                    filters,
                    options,
                    older_than_days: olderThanDays,
                });
                this.notification.add(_t("Preset \"%s\" saved.", name), { type: "success" });
                await this.load();
            },
        });
    }

    runPreset(preset) {
        this.dialog.add(RunPresetDialog, {
            preset,
            formatDate: (value) => this.formatDate(value),
            relativeDate: (value) => this.relativeDate(value),
            onRun: async () => {
                this.state.busyKey = `preset_${preset.id}`;
                try {
                    this.notify(await this.orm.call(MODEL, "run_preset", [preset.id]), true);
                } finally {
                    this.state.busyKey = false;
                    await this.load();
                }
            },
        });
    }

    async editPreset(preset) {
        const action = await this.orm.call("data.remove.preset", "action_edit_dialog", [[preset.id]]);
        await this.action.doAction(action, { onClose: () => this.load() });
    }

    openPresets() {
        this.action.doAction("data_remove.data_remove_preset_action");
    }

    openHistory() {
        this.action.doAction("data_remove.data_remove_log_action");
    }

    /** List of the records of one table of a card (of a filtered cleanup with ``filters``). */
    async viewModelRecords(card, model, filters = null, linkKey = false) {
        const { action, visibility } = await this.orm.call(MODEL, "get_model_records_action", [card.key, model], {
            filters,
            link_key: linkKey || null,
        });
        await this.action.doAction(action);
        if (visibility.hidden) {
            this.notifyHidden();
        }
    }

    /** Tell (only when it is the case) that the list does not show all the records, and why. */
    notifyHidden() {
        const intro = _t(
            "Some records are hidden from this list by your access rights. The cleanup still deletes them. They can be hidden because they:"
        );
        const reasons = [
            _t("belong to a company that is not selected in the company switcher, or to a company you cannot access;"),
            _t("are private records of other users (e.g. private tasks), visible only to them;"),
            _t("are restricted by the access rules of the app (e.g. projects visible to their followers only)."),
        ];
        const items = reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join("");
        this.notification.add(markup(`<div>${escapeHtml(intro)}</div><ul class="mb-0 mt-1 ps-3">${items}</ul>`), {
            title: _t("Some records are hidden"),
            type: "warning",
            sticky: true,
        });
    }

    onFilter(card) {
        this.dialog.add(FilterDialog, {
            card,
            accent: this.cardAccent(card),
            companies: this.state.data.companies,
            onViewModel: (model, filters, linkKey) => this.viewModelRecords(card, model, filters, linkKey),
            onSavePreset: (filters, options, suggestedDays) =>
                this.savePreset({
                    defaultName: card.label,
                    withDateRule: Boolean(card.filter.date_label),
                    suggestedDays,
                    key: card.key,
                    filters,
                    options,
                }),
            onDelete: (filters, options, rows, links, total) => {
                const lines = [...rows, ...links.flatMap((link) => link.rows)]
                    .filter((row) => row.count)
                    .map((row) => `  • ${row.label}: ${formatInteger(row.count)}`);
                this.confirm({
                    title: _t("Delete filtered %s", card.label),
                    body: [
                        _t("%s record(s) matching your filters will be permanently deleted:", formatInteger(total)),
                        ...lines,
                        "",
                        _t("There is no undo. Do you want to continue?"),
                    ].join("\n"),
                    confirmLabel: _t("Delete %s record(s)", formatInteger(total)),
                    key: card.key,
                    kwargs: { filters, options },
                });
            },
        });
    }

    confirm({ title, body, confirmLabel, key, kwargs }) {
        this.dialog.add(ConfirmationDialog, {
            title,
            body,
            confirmLabel,
            confirmClass: "btn-danger",
            confirm: () => {
                this.run(key, kwargs);
            },
            cancel: () => {},
        });
    }

    /**
     * @param {string} key cleanup key, or "all"
     * @param {{filters?: Object, options?: Object}} kwargs see run_cleanup
     */
    async run(key, kwargs = {}) {
        this.state.busyKey = key;
        try {
            const result = await this.orm.call(MODEL, "run_cleanup", [key], kwargs);
            this.notify(result, true);
        } finally {
            this.state.busyKey = false;
            await this.load();
        }
    }

    async onRecomputeNames() {
        this.state.busyKey = "names";
        try {
            this.notify(await this.orm.call(MODEL, "recompute_complete_names", []), false);
        } finally {
            this.state.busyKey = false;
        }
    }

    notify(result, withDetails) {
        this.notification.add(result.message, {
            title: result.title,
            type: result.type,
            sticky: result.type !== "success",
            buttons: withDetails
                ? [{ name: _t("View details"), primary: true, onClick: () => this.openLastResult() }]
                : [],
        });
    }

    openLastResult() {
        if (!this.state.data?.last_result) {
            return;
        }
        this.dialog.add(LastResultDialog, {
            lastRun: this.lastRun,
            lastResult: this.state.data.last_result,
        });
    }
}

registry.category("actions").add("data_remove_dashboard", DataRemoveDashboard);
