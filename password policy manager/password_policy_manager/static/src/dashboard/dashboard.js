/** @odoo-module **/
// Part of AGBE India. See LICENSE file for full copyright and licensing details.
import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class PasswordPolicyDashboard extends Component {
    static template = "password_policy_manager.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.data = await this.orm.call("res.users", "get_password_policy_dashboard", []);
    }

    get cards() {
        const d = this.state.data;
        return [
            { key: "total", label: _t("Users in Scope"), value: d.total, filter: "filter_in_scope", tone: "neutral",
              hint: _t("%(internal)s internal, %(portal)s portal", { internal: d.internal, portal: d.portal }) },
            { key: "compliant", label: _t("Compliant"), value: d.compliant, filter: "filter_compliant", tone: "success",
              hint: _t("Password valid, no change required") },
            { key: "expiring", label: _t("Expiring Soon"), value: d.expiring, filter: "filter_expiring", tone: "warning",
              hint: d.expiry_enabled ? _t("Within %(days)s days", { days: d.warning_days }) : _t("Expiry is off") },
            { key: "expired", label: _t("Expired"), value: d.expired, filter: "filter_expired", tone: "danger",
              hint: d.expiry_enabled ? _t("Older than %(days)s days", { days: d.expiry_days }) : _t("Expiry is off") },
            { key: "reset", label: _t("Change Required"), value: d.reset, filter: "filter_reset", tone: "danger",
              hint: _t("Forced by an administrator") },
            { key: "never_changed", label: _t("Never Changed"), value: d.never_changed, filter: "filter_never_changed",
              tone: "neutral", hint: _t("Since the module was installed") },
        ];
    }

    get complianceTone() {
        const pct = this.state.data.compliance;
        return pct >= 90 ? "success" : pct >= 70 ? "warning" : "danger";
    }

    openList(filter) {
        this.action.doAction("password_policy_manager.action_res_users_password_status", {
            additionalContext: { search_default_filter_in_scope: 0, [`search_default_${filter}`]: 1 },
        });
    }

    openSettings() {
        this.action.doAction("base_setup.action_general_configuration");
    }
}

registry.category("actions").add("password_policy_manager.dashboard", PasswordPolicyDashboard);
