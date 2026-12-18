import { Component } from "@odoo/owl";
import { evaluatePasswordRules } from "./password_rules";

/**
 * Checklist card body: header with "met/total", a progress bar and the rules
 * still missing. Met rules slide out of the list and come back if they break
 * again. Shared by the signup page and the backend password field.
 */
export class PasswordChecklist extends Component {
    static template = "password_policy_manager.PasswordChecklist";
    static props = {
        password: { type: String, optional: true },
        policy: Object,
    };

    get rules() {
        return evaluatePasswordRules(this.props.password, this.props.policy);
    }

    get summary() {
        const rules = this.rules;
        const met = rules.filter((rule) => rule.met).length;
        const percent = Math.round((met / rules.length) * 100);
        const allMet = met === rules.length;
        return {
            rules,
            met,
            total: rules.length,
            percent,
            allMet,
            level: allMet ? "strong" : percent < 50 ? "weak" : "medium",
        };
    }
}
