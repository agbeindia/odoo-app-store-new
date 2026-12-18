import { Component, onWillStart, reactive, useEffect, useState } from "@odoo/owl";
import { usePopover } from "@web/core/popover/popover_hook";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { CharField, charField } from "@web/views/fields/char/char_field";
import { PasswordChecklist } from "../core/password_checklist";

/** Popover content: re-renders on every keystroke through the shared reactive state. */
export class PasswordChecklistPopover extends Component {
    static template = "password_policy_manager.PasswordChecklistPopover";
    static components = { PasswordChecklist };
    static props = {
        state: Object,
        policy: Object,
        close: { type: Function, optional: true },
    };

    setup() {
        this.state = useState(this.props.state);
    }
}

/**
 * Char field (use with password="True") that shows the live password
 * checklist in a popover while the user types. It is opened through the
 * popover service so it is never clipped (e.g. inside an editable list).
 * When the policy is disabled it behaves exactly like a plain char field.
 *
 * Purely a help for the user: the server checks the password again.
 */
export class PasswordComplexityField extends CharField {
    setup() {
        super.setup();
        this.orm = useService("orm");
        this.checklist = reactive({ password: "" });
        this.popover = usePopover(PasswordChecklistPopover, {
            position: "bottom-start",
            closeOnClickAway: false,
            popoverClass: "o_pcm_backend_popover",
        });
        onWillStart(async () => {
            this.policy = await this.orm.call("res.users", "get_password_complexity_policy", []);
        });
        useEffect(
            (input) => {
                if (!input || !this.policy?.enabled) {
                    return;
                }
                // res.users._change_password strips the value before checking it
                const update = () => {
                    this.checklist.password = (input.value || "").trim();
                };
                const open = () => {
                    update();
                    if (!this.popover.isOpen) {
                        this.popover.open(input, { state: this.checklist, policy: this.policy });
                    }
                };
                const close = () => this.popover.close();
                input.addEventListener("input", update);
                input.addEventListener("focus", open);
                input.addEventListener("blur", close);
                if (document.activeElement === input) {
                    open();
                }
                return () => {
                    input.removeEventListener("input", update);
                    input.removeEventListener("focus", open);
                    input.removeEventListener("blur", close);
                    close();
                };
            },
            () => [this.input.el]
        );
    }
}

export const passwordComplexityField = {
    ...charField,
    component: PasswordComplexityField,
    displayName: "Password (with complexity checklist)",
};

registry.category("fields").add("password_complexity", passwordComplexityField);
