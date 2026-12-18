import { _t } from "@web/core/l10n/translation";

// Must match the server-side definition (models/res_users.py): ASCII only.
// Whitespace and non-ASCII letters, digits and symbols never count.
const SPECIAL_CHARS = new Set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~");
const UPPERCASE = /[A-Z]/;
const LOWERCASE = /[a-z]/;
const NUMBER = /[0-9]/;

/**
 * Evaluate a password against the policy, like
 * res.users._get_password_complexity_errors() does on the server.
 *
 * @param {string} password
 * @param {Object} policy as returned by res.users._get_password_complexity_policy()
 * @returns {{id: string, label: string, met: boolean}[]} enabled rules only
 */
export function evaluatePasswordRules(password, policy) {
    password = password || "";
    const chars = [...password]; // code points, like len() in Python
    const rules = [
        {
            id: "length",
            label: _t("At least %s characters", policy.min_length),
            met: chars.length >= policy.min_length,
        },
    ];
    if (policy.require_uppercase) {
        rules.push({ id: "uppercase", label: _t("One uppercase letter (A-Z)"), met: UPPERCASE.test(password) });
    }
    if (policy.require_lowercase) {
        rules.push({ id: "lowercase", label: _t("One lowercase letter (a-z)"), met: LOWERCASE.test(password) });
    }
    if (policy.require_number) {
        rules.push({ id: "number", label: _t("One number (0-9)"), met: NUMBER.test(password) });
    }
    if (policy.require_special) {
        rules.push({
            id: "special",
            label: _t("One special character (e.g. @ # $ !)"),
            met: chars.some((c) => SPECIAL_CHARS.has(c)),
        });
    }
    return rules;
}

/**
 * @param {string} password
 * @param {Object} policy
 * @returns {boolean} true when the policy is disabled or every rule is met
 */
export function isPasswordCompliant(password, policy) {
    return !policy?.enabled || evaluatePasswordRules(password, policy).every((rule) => rule.met);
}
