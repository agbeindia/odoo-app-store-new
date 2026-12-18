import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";
import { onMounted, onWillUnmount, status, useComponent } from "@odoo/owl";

/** Polling period (seconds) while the tab is visible when the interval is 0. */
export const ZERO_INTERVAL_POLL = 5;

/**
 * Elements whose presence means the user is in the middle of something:
 * a dialog, a dropdown/popover (calendar quick view, filters menu, ...) or a
 * kanban/list drag and drop.
 */
const BUSY_SELECTOR = ".modal, .o_dialog, .o_popover, .o_dragged";

/**
 * True when the user should not be disturbed, whatever view is open.
 * Typing in the search bar is fine (the control panel is not re-rendered).
 */
export function isUserBusy() {
    if (document.querySelector(BUSY_SELECTOR)) {
        return true;
    }
    const active = document.activeElement;
    if (!active || active === document.body) {
        return false;
    }
    const editable =
        active.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName);
    return editable && !active.closest(".o_control_panel");
}

export const autoRefreshService = {
    start() {
        const config = session.auto_refresh || {};
        const enabled = Boolean(config.enabled);
        const parsed = parseInt(config.interval, 10);
        const interval = Number.isNaN(parsed) || parsed < 0 ? 30 : parsed;
        const periodMs = (interval || ZERO_INTERVAL_POLL) * 1000;
        const modelScope = ["selected", "except"].includes(config.model_scope)
            ? config.model_scope
            : "all";
        const models = new Set(Array.isArray(config.models) ? config.models : []);
        // Missing keys (older server data) mean "on", like the server default.
        const notifyChanges = enabled && config.notify_changes !== false;
        const conflictAlert = enabled && config.conflict_alert !== false;

        /**
         * Whether views of this model take part in the auto-refresh, according
         * to the "Apply To" setting (all / selected only / all except selected).
         */
        function appliesTo(resModel) {
            if (modelScope === "selected") {
                return models.has(resModel);
            }
            if (modelScope === "except") {
                return !models.has(resModel);
            }
            return true;
        }

        /** @type {Set<{component: any, canRefresh: Function, refresh: Function}>} */
        const targets = new Set();
        let timer = null;
        let running = false;
        let hiddenSince = null;

        /**
         * Refresh one view, or, when it may not be refreshed (user busy,
         * unsaved changes, ...), run its optional `whileBusy` check instead
         * (the edit-conflict check of the form view).
         */
        async function refreshTarget(target, busy) {
            const { component } = target;
            if (status(component) !== "mounted") {
                return;
            }
            let refreshed = false;
            try {
                // canRefresh may be async (form dirty check): re-check after it.
                if (
                    !busy &&
                    (await target.canRefresh()) &&
                    status(component) === "mounted" &&
                    !isUserBusy()
                ) {
                    refreshed = true;
                    await target.refresh();
                }
            } catch (error) {
                // Stop refreshing this view rather than failing every interval
                // (e.g. the record was deleted or access was revoked).
                targets.delete(target);
                console.warn("agbe_web_auto_refresh: refresh failed, disabled for this view", error);
                return;
            }
            if (!refreshed && target.whileBusy && status(component) === "mounted") {
                try {
                    await target.whileBusy();
                } catch (error) {
                    console.warn("agbe_web_auto_refresh: check failed", error);
                }
            }
        }

        async function refreshAll() {
            if (running || document.hidden || !targets.size) {
                return;
            }
            running = true;
            try {
                const busy = isUserBusy();
                for (const target of [...targets]) {
                    if (targets.has(target)) {
                        await refreshTarget(target, busy);
                    }
                }
            } finally {
                running = false;
            }
        }

        function startTimer() {
            stopTimer();
            timer = browser.setInterval(refreshAll, periodMs);
        }

        function stopTimer() {
            if (timer) {
                browser.clearInterval(timer);
                timer = null;
            }
        }

        function onVisibilityChange() {
            if (document.hidden) {
                hiddenSince = Date.now();
                stopTimer();
                return;
            }
            const hiddenFor = hiddenSince === null ? 0 : Date.now() - hiddenSince;
            hiddenSince = null;
            if (interval === 0 || hiddenFor >= interval * 1000) {
                refreshAll();
            }
            startTimer();
        }

        if (enabled) {
            document.addEventListener("visibilitychange", onVisibilityChange);
            if (document.hidden) {
                hiddenSince = Date.now();
            } else {
                startTimer();
            }
        }

        return {
            enabled,
            interval,
            modelScope,
            appliesTo,
            notifyChanges,
            conflictAlert,
            register(target) {
                targets.add(target);
            },
            unregister(target) {
                targets.delete(target);
            },
            /** Exposed for tests / manual triggering. */
            refreshAll,
        };
    },
};

registry.category("services").add("auto_refresh", autoRefreshService);

/**
 * Register the current view controller for auto-refresh while it is mounted.
 * Controllers opened inside a dialog, and views of models excluded by the
 * "Apply To" setting, are never refreshed (nor polled).
 *
 * @param {Object} params
 * @param {() => boolean | Promise<boolean>} params.canRefresh
 * @param {() => Promise<void> | void} params.refresh
 * @param {() => Promise<void> | void} [params.whileBusy] called on a tick
 *      when the view is not refreshed (user busy, unsaved changes, ...)
 * @returns {Object|null} the auto_refresh service, or null when this view
 *      does not take part
 */
export function useAutoRefresh({ canRefresh, refresh, whileBusy }) {
    const component = useComponent();
    const autoRefresh = useService("auto_refresh");
    if (
        !autoRefresh.enabled ||
        component.env.inDialog ||
        !autoRefresh.appliesTo(component.props.resModel)
    ) {
        return null;
    }
    const target = {
        component,
        canRefresh: canRefresh.bind(component),
        refresh: refresh.bind(component),
        whileBusy: whileBusy?.bind(component),
    };
    onMounted(() => autoRefresh.register(target));
    onWillUnmount(() => autoRefresh.unregister(target));
    return autoRefresh;
}
