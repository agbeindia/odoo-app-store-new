import { Component, useExternalListener, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { PasswordChecklist } from "../core/password_checklist";
import { isPasswordCompliant } from "../core/password_rules";

/**
 * Live checklist under a password field of a frontend page: signup and reset
 * password (views/auth_signup_templates.xml) and the portal security page
 * (password_policy_manager_portal). Mounted through <owl-component>.
 *
 * Purely a help for the user: the server checks the password again.
 */
export class SignupPasswordChecklist extends Component {
    static template = "password_policy_manager.SignupPasswordChecklist";
    static components = { PasswordChecklist };
    static props = {
        selector: String,
        policy: Object,
        // the server strips the value before checking it (e.g. portal)
        trim: { type: Boolean, optional: true },
    };

    setup() {
        this.input = document.querySelector(this.props.selector);
        this.state = useState({
            password: this.readPassword(),
            focused: !!this.input && document.activeElement === this.input,
            touched: false,
        });
        // Leave the field's classes alone until the user types: the page may
        // show a server-side error with "is-invalid" (portal security page).
        this.dirty = false;
        if (!this.input) {
            return;
        }
        useExternalListener(this.input, "input", () => {
            this.dirty = true;
            this.state.password = this.readPassword();
            this.updateValidity();
        });
        useExternalListener(this.input, "focus", () => {
            this.state.focused = true;
            this.updateValidity();
        });
        useExternalListener(this.input, "blur", () => {
            this.state.focused = false;
            this.state.touched = true;
            this.updateValidity();
        });
        this.updateValidity();
    }

    readPassword() {
        const value = this.input?.value || "";
        return this.props.trim ? value.trim() : value;
    }

    /**
     * Block the native form submit while rules are missing (the browser shows
     * the message), and mark the field invalid once the user left it.
     * An empty field is left to the standard "required" validation.
     */
    updateValidity() {
        const password = this.state.password;
        const compliant = isPasswordCompliant(password, this.props.policy);
        const invalid = !!password && !compliant;
        this.input.setCustomValidity(
            invalid ? _t("Your password does not meet all the requirements yet.") : ""
        );
        if (!this.dirty) {
            return;
        }
        this.input.classList.toggle("is-invalid", invalid && this.state.touched && !this.state.focused);
        this.input.classList.toggle("is-valid", !!password && compliant);
    }
}

registry.category("public_components").add("password_complexity_checklist", SignupPasswordChecklist);
