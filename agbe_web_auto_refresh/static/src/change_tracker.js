/**
 * Helpers to compare record data before and after an auto-refresh, and to
 * find out who changed a record. Used for the green "updated" notification
 * and for the edit-conflict alert.
 *
 * Values may come from a loaded record (parsed: luxon dates, StaticList for
 * x2many, {id, display_name} for many2one) or straight from web_read (raw:
 * date strings, arrays of objects). Both are turned into the same comparable
 * form, so a raw server value can be compared with a parsed one.
 */
import { _t } from "@web/core/l10n/translation";
import {
    deserializeDate,
    deserializeDateTime,
    formatDate,
    formatDateTime,
    serializeDate,
    serializeDateTime,
} from "@web/core/l10n/dates";
import { user } from "@web/core/user";
import { formatFloat } from "@web/core/utils/numbers";

/** Field types that are never compared (no reliable common format). */
const SKIPPED_TYPES = new Set([
    "binary",
    "json",
    "properties",
    "properties_definition",
    "reference",
    "many2one_reference",
]);
/** Fields whose change alone is not news for the user. */
const SKIPPED_FIELDS = new Set(["write_date", "write_uid", "__last_update"]);

const MAX_TEXT = 40;

function isDateObject(value) {
    return Boolean(value && typeof value === "object" && typeof value.toISO === "function");
}

function isStaticList(value) {
    return Boolean(value && typeof value === "object" && Array.isArray(value.records));
}

/**
 * Non-stored fields are computed again at every read and some depend on the
 * current time (e.g. the expected date of a sale order): they would show up
 * as "changed" at every refresh, so they are not compared.
 */
function skipField(name, field) {
    return (
        !field ||
        SKIPPED_FIELDS.has(name) ||
        SKIPPED_TYPES.has(field.type) ||
        field.store === false
    );
}

/** Comparable (JSON-friendly) form of a scalar value. */
function scalarKey(field, value) {
    switch (field.type) {
        case "many2one":
            if (Array.isArray(value)) {
                return value[0];
            }
            return value && typeof value === "object" ? value.id : value || false;
        case "date":
            return isDateObject(value) ? serializeDate(value) : value || false;
        case "datetime":
            return isDateObject(value) ? serializeDateTime(value) : value || false;
        case "boolean":
            return Boolean(value);
        case "integer":
        case "float":
        case "monetary":
            return value || 0;
        case "html":
            return String(value || "") || false;
        default:
            return value || false;
    }
}

/** Short text for the notification, for a parsed value. */
export function displayValue(field, value) {
    if (field.type === "boolean") {
        return value ? _t("Yes") : _t("No");
    }
    if (["integer", "float", "monetary"].includes(field.type)) {
        if (field.type === "integer") {
            return String(value || 0);
        }
        return formatFloat(value || 0, { digits: field.digits || [16, 2] });
    }
    if (value === false || value === null || value === undefined || value === "") {
        return "—";
    }
    let text;
    switch (field.type) {
        case "many2one":
            text = Array.isArray(value) ? value[1] : value.display_name || "";
            break;
        case "selection": {
            const option = (field.selection || []).find(([key]) => key === value);
            text = option ? option[1] : String(value);
            break;
        }
        case "date":
            text = formatDate(isDateObject(value) ? value : deserializeDate(value));
            break;
        case "datetime":
            text = formatDateTime(isDateObject(value) ? value : deserializeDateTime(value));
            break;
        case "html":
            return null; // too long to show
        default:
            text = String(value);
    }
    return text.length > MAX_TEXT ? text.slice(0, MAX_TEXT - 1) + "…" : text;
}

/** Name to show for a record (list row, kanban card, one2many line). */
export function recordName(data, resId) {
    const name = data.display_name || data.name;
    if (name && typeof name === "string") {
        const firstLine = name.split("\n")[0].trim();
        return firstLine.length > MAX_TEXT ? firstLine.slice(0, MAX_TEXT - 1) + "…" : firstLine;
    }
    return resId ? `#${resId}` : _t("New line");
}

/**
 * Snapshot of a record: {fieldName: {key, text, lines?}}.
 * `fieldNames` defaults to the keys of `data`.
 */
export function snapshotValues(data, fields, subFieldsOf = () => null) {
    const snap = {};
    for (const name in data) {
        const field = fields[name];
        if (skipField(name, field)) {
            continue;
        }
        const value = data[name];
        if (field.type === "one2many" || field.type === "many2many") {
            const lines = {};
            const order = [];
            if (isStaticList(value)) {
                for (const record of value.records) {
                    lines[record.resId || record.id] = {
                        name: recordName(record.data, record.resId),
                        values: snapshotValues(record.data, record.fields),
                    };
                    order.push(record.resId || record.id);
                }
            } else if (Array.isArray(value)) {
                const subFields = subFieldsOf(name) || {};
                for (const item of value) {
                    if (typeof item === "number") {
                        lines[item] = { name: `#${item}`, values: {} };
                        order.push(item);
                    } else if (item && typeof item === "object" && !Array.isArray(item)) {
                        const { id, ...rest } = item;
                        lines[id] = {
                            name: recordName(rest, id),
                            values: snapshotValues(rest, subFields),
                        };
                        order.push(id);
                    }
                }
            }
            snap[name] = { key: JSON.stringify(order), lines };
        } else {
            snap[name] = {
                key: JSON.stringify(scalarKey(field, value)),
                text: displayValue(field, value),
            };
        }
    }
    return snap;
}

function sameValues(before, after) {
    for (const name in before) {
        if (name in after && !sameEntry(before[name], after[name])) {
            return false;
        }
    }
    return true;
}

function sameEntry(before, after) {
    if (before.key !== after.key) {
        return false;
    }
    if (before.lines) {
        for (const id in before.lines) {
            if (!sameValues(before.lines[id].values, after.lines[id]?.values || {})) {
                return false;
            }
        }
    }
    return true;
}

/** Names of the fields whose value differs (compared on common fields only). */
export function changedFieldNames(before, after) {
    return Object.keys(before).filter((name) => name in after && !sameEntry(before[name], after[name]));
}

/**
 * Human readable changes between two snapshots of the same record, e.g.
 * ["Unit Price: 50.00 → 150.00", "Order Lines › Widget: Quantity 1.00 → 2.00",
 *  "Order Lines: 1 line added"].
 */
export function describeChanges(before, after, fields, subFieldsOf = () => null) {
    const result = [];
    for (const name of changedFieldNames(before, after)) {
        const field = fields[name];
        const label = field.string || name;
        const b = before[name];
        const a = after[name];
        if (b.lines) {
            for (const id in a.lines) {
                const old = b.lines[id];
                if (!old) {
                    continue;
                }
                const line = a.lines[id];
                for (const sub of Object.keys(old.values)) {
                    const ov = old.values[sub];
                    const nv = line.values[sub];
                    if (nv && !sameEntry(ov, nv)) {
                        const subLabel = subFieldsOf(name)?.[sub]?.string || sub;
                        const detail =
                            ov.text !== undefined && ov.text !== null && nv.text !== null
                                ? ` ${ov.text} → ${nv.text}`
                                : "";
                        result.push(`${label} › ${line.name}: ${subLabel}${detail}`);
                    }
                }
            }
            const added = Object.keys(a.lines).filter((id) => !(id in b.lines)).length;
            const removed = Object.keys(b.lines).filter((id) => !(id in a.lines)).length;
            if (added) {
                result.push(_t("%(label)s: %(count)s line(s) added", { label, count: added }));
            }
            if (removed) {
                result.push(_t("%(label)s: %(count)s line(s) removed", { label, count: removed }));
            }
            if (!added && !removed && !result.some((r) => r.startsWith(`${label} ›`))) {
                result.push(label);
            }
        } else if (b.text !== null && a.text !== null && b.text !== undefined) {
            result.push(`${label}: ${b.text} → ${a.text}`);
        } else {
            result.push(label);
        }
    }
    return result;
}

/** Snapshot of the records currently shown by a list or kanban root. */
export function snapshotList(root) {
    const records = new Map();
    const visit = (list) => {
        if (!list) {
            return;
        }
        if (list.groups) {
            for (const group of list.groups) {
                if (!group.isFolded) {
                    visit(group.list);
                }
            }
            return;
        }
        for (const record of list.records || []) {
            if (record.resId) {
                records.set(record.resId, {
                    name: recordName(record.data, record.resId),
                    values: snapshotValues(record.data, record.fields),
                });
            }
        }
    };
    visit(root);
    return records;
}

/** {updated: [{id, name}], added: [...], removed: [...]} between two list snapshots. */
export function diffLists(before, after) {
    const updated = [];
    const added = [];
    const removed = [];
    for (const [id, rec] of after) {
        const old = before.get(id);
        if (!old) {
            added.push({ id, name: rec.name });
        } else if (!sameValues(old.values, rec.values)) {
            updated.push({ id, name: rec.name });
        }
    }
    for (const [id, rec] of before) {
        if (!after.has(id)) {
            removed.push({ id, name: rec.name });
        }
    }
    return { updated, added, removed };
}

/** Models without write_date / write_uid (no log access): asked only once. */
const modelsWithoutStamps = new Set();

/**
 * Last-write info per record: Map(id => {writeDate, writerId, writerName}).
 * Deleted records (or records the user cannot read any more) are missing.
 * Returns null when the model has no write_uid / write_date.
 */
export async function fetchStamps(orm, resModel, ids) {
    if (modelsWithoutStamps.has(resModel) || !ids.length) {
        return modelsWithoutStamps.has(resModel) ? null : new Map();
    }
    let rows;
    try {
        rows = await orm.silent.searchRead(
            resModel,
            [["id", "in", ids]],
            ["write_date", "write_uid"],
            { context: { active_test: false } }
        );
    } catch {
        modelsWithoutStamps.add(resModel);
        return null;
    }
    const stamps = new Map();
    for (const row of rows) {
        stamps.set(row.id, {
            writeDate: row.write_date,
            writerId: row.write_uid?.[0] || false,
            writerName: row.write_uid?.[1] || "",
        });
    }
    return stamps;
}

/** First letter in upper case ("you changed..." -> "You changed..."). */
export function capitalize(text) {
    const str = String(text);
    return str.charAt(0).toUpperCase() + str.slice(1);
}

/** "you" for the current user, the user's name otherwise. */
export function writerLabel(stamp) {
    if (!stamp?.writerId) {
        return "";
    }
    return stamp.writerId === user.userId ? _t("you") : stamp.writerName;
}

/** "Rohit", "Rohit and you", "Rohit, Neha and 2 others". */
export function joinNames(names, max = 3) {
    const unique = [...new Set(names.filter(Boolean))];
    if (unique.length <= 1) {
        return unique[0] || "";
    }
    if (unique.length > max) {
        const rest = unique.length - max;
        return _t("%(names)s and %(count)s others", { names: unique.slice(0, max).join(", "), count: rest });
    }
    return _t("%(names)s and %(last)s", {
        names: unique.slice(0, -1).join(", "),
        last: unique.at(-1),
    });
}

/** "S00001, S00004 and 3 more". */
export function joinRecords(items, max = 3) {
    const names = items.map((item) => item.name);
    if (names.length <= max) {
        return names.join(", ");
    }
    return _t("%(names)s and %(count)s more", { names: names.slice(0, max).join(", "), count: names.length - max });
}
