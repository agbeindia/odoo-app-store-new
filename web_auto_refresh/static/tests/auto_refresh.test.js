import { describe, expect, test } from "@odoo/hoot";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import {
    contains,
    defineModels,
    defineWebModels,
    fields,
    getService,
    models,
    mountView,
    MockServer,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { session } from "@web/session";

describe.current.tags("desktop");

class Partner extends models.Model {
    name = fields.Char();
    write_uid = fields.Many2one({ relation: "res.users" });

    _records = [
        { id: 1, name: "Alpha" },
        { id: 2, name: "Bravo" },
        { id: 3, name: "Charlie" },
        { id: 4, name: "Delta" },
        { id: 5, name: "Echo" },
    ];

    _views = {
        list: `<list limit="2"><field name="name"/></list>`,
        form: `<form><sheet><field name="name"/></sheet></form>`,
    };
}

class OrderLine extends models.Model {
    _name = "order.line";
    name = fields.Char();
    price_unit = fields.Float();
    order_id = fields.Many2one({ relation: "order" });

    _records = [{ id: 1, name: "Widget", price_unit: 50, order_id: 1 }];
}

class Order extends models.Model {
    name = fields.Char();
    write_uid = fields.Many2one({ relation: "res.users" });
    line_ids = fields.One2many({ relation: "order.line", relation_field: "order_id" });

    _records = [{ id: 1, name: "S00001", line_ids: [1] }];

    _views = {
        form: `<form><sheet>
            <field name="name"/>
            <field name="line_ids">
                <list editable="bottom"><field name="name"/><field name="price_unit"/></list>
            </field>
        </sheet></form>`,
    };
}

defineWebModels();
defineModels([Partner, Order, OrderLine]);

let stampSeconds = 0;

/** Simulate another user saving a record (new write date and writer). */
function saveAsOtherUser(model, id, values) {
    stampSeconds++;
    const rohit =
        MockServer.env["res.users"].search([["login", "=", "rohit"]])[0] ||
        MockServer.env["res.users"].create({
            name: "Rohit",
            login: "rohit",
            partner_id: MockServer.env["res.partner"].create({ name: "Rohit" }),
        });
    MockServer.env[model].write([id], {
        ...values,
        write_uid: rohit,
        write_date: `2030-01-01 10:00:${String(stampSeconds).padStart(2, "0")}`,
    });
}

function enableAutoRefresh(interval = 30, scope = {}) {
    patchWithCleanup(session, { auto_refresh: { enabled: true, interval, ...scope } });
}

async function refreshNow() {
    await getService("auto_refresh").refreshAll();
    await animationFrame();
}

function renameOnServer(id, name) {
    MockServer.env["partner"].write([id], { name });
}

test("list: refresh keeps the current page and shows new data", async () => {
    enableAutoRefresh();
    await mountView({ type: "list", resModel: "partner" });
    await contains(".o_pager_next").click();
    expect(".o_pager_value").toHaveText("3-4");
    expect(".o_data_row:first .o_data_cell").toHaveText("Charlie");

    renameOnServer(3, "Charlie (updated)");
    await refreshNow();

    expect(".o_pager_value").toHaveText("3-4");
    expect(".o_data_row:first .o_data_cell").toHaveText("Charlie (updated)");
});

test("list: no refresh while records are selected", async () => {
    enableAutoRefresh();
    await mountView({ type: "list", resModel: "partner" });
    await contains(".o_data_row:first .o_list_record_selector input").click();
    // Move the focus away from the checkbox so only the selection blocks.
    document.activeElement.blur();

    renameOnServer(1, "Alpha (updated)");
    await refreshNow();

    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha");
    expect(".o_data_row:first .o_list_record_selector input").toBeChecked();
});

test("form: clean form is refreshed, dirty form is not", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });

    renameOnServer(1, "Alpha v2");
    await refreshNow();
    expect(".o_field_widget[name=name] input").toHaveValue("Alpha v2");

    await contains(".o_field_widget[name=name] input").edit("My unsaved text", {
        confirm: "blur",
    });
    document.activeElement.blur();
    renameOnServer(1, "Alpha v3");
    await refreshNow();
    expect(".o_field_widget[name=name] input").toHaveValue("My unsaved text");
});

test("timer: view refreshes by itself after the interval", async () => {
    enableAutoRefresh(30);
    await mountView({ type: "list", resModel: "partner" });

    renameOnServer(1, "Alpha (timer)");
    await advanceTime(29000);
    await animationFrame();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha");

    await advanceTime(1500);
    await animationFrame();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha (timer)");
});

test("form: one2many line changed on the server is refreshed", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "order", resId: 1 });
    expect(".o_field_one2many .o_data_row [name=price_unit]").toHaveText("50.00");

    MockServer.env["order.line"].write([1], { price_unit: 150 });
    await refreshNow();
    expect(".o_field_one2many .o_data_row [name=price_unit]").toHaveText("150.00");
});

test("disabled: nothing is refreshed", async () => {
    patchWithCleanup(session, { auto_refresh: { enabled: false, interval: 30 } });
    await mountView({ type: "list", resModel: "partner" });
    expect(getService("auto_refresh").enabled).toBe(false);

    renameOnServer(1, "Alpha (updated)");
    await refreshNow();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha");
});

test("models: 'selected only' refreshes listed models, not others", async () => {
    enableAutoRefresh(30, { model_scope: "selected", models: ["order"] });
    await mountView({ type: "list", resModel: "partner" });
    expect(getService("auto_refresh").appliesTo("order")).toBe(true);

    renameOnServer(1, "Alpha (updated)");
    await refreshNow();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha");
});

test("models: 'selected only' refreshes a listed model", async () => {
    enableAutoRefresh(30, { model_scope: "selected", models: ["partner"] });
    await mountView({ type: "list", resModel: "partner" });

    renameOnServer(1, "Alpha (updated)");
    await refreshNow();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha (updated)");
});

test("models: 'all except' skips the listed models", async () => {
    enableAutoRefresh(30, { model_scope: "except", models: ["partner"] });
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    expect(getService("auto_refresh").appliesTo("order")).toBe(true);

    renameOnServer(1, "Alpha (updated)");
    await refreshNow();
    expect(".o_field_widget[name=name] input").toHaveValue("Alpha");
});

test("notify: form lists the changed line value and who saved it", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "order", resId: 1 });

    MockServer.env["order.line"].write([1], { price_unit: 150 });
    saveAsOtherUser("order", 1, {});
    await refreshNow();

    expect(".o_notification:has(.bg-success)").toHaveCount(1);
    expect(".o_notification").toHaveText(/S00001 updated by Rohit/);
    expect(".o_notification").toHaveText(/Widget: .*50\.00 → 150\.00/);
});

test("notify: list tells which records changed and who saved them", async () => {
    enableAutoRefresh();
    await mountView({ type: "list", resModel: "partner" });

    saveAsOtherUser("partner", 1, { name: "Alpha (updated)" });
    await refreshNow();

    expect(".o_notification").toHaveCount(1);
    expect(".o_notification").toHaveText(/Updated by Rohit/);
    expect(".o_notification").toHaveText(/Updated: Alpha \(updated\)/);
});

test("notify: nothing changed, no notification; option off, no notification", async () => {
    enableAutoRefresh(30, { notify_changes: false });
    await mountView({ type: "list", resModel: "partner" });
    await refreshNow();
    expect(".o_notification").toHaveCount(0);

    saveAsOtherUser("partner", 1, { name: "Alpha (updated)" });
    await refreshNow();
    expect(".o_data_row:first .o_data_cell").toHaveText("Alpha (updated)");
    expect(".o_notification").toHaveCount(0);
});

test("conflict: warning while editing keeps my text, Show latest loads theirs", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });
    document.activeElement.blur();

    saveAsOtherUser("partner", 1, { name: "Theirs" });
    await refreshNow();

    expect(".o_field_widget[name=name] input").toHaveValue("Mine");
    expect(".o_notification:has(.bg-warning)").toHaveCount(1);
    expect(".o_notification").toHaveText(/Rohit changed this record/);
    expect(".o_notification").toHaveText(/Name: Alpha → Theirs/);
    expect(".o_notification").toHaveText(/You changed the same field/);

    // Checked again on the next tick: no second warning for the same change.
    await refreshNow();
    expect(".o_notification").toHaveCount(1);

    await contains(".o_notification button:contains(Show latest)").click();
    await animationFrame();
    expect(".o_field_widget[name=name] input").toHaveValue("Theirs");
    expect(".o_notification:has(.bg-warning)").toHaveCount(0);
});

test("conflict: no warning when nobody else saved", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });
    document.activeElement.blur();
    await refreshNow();
    expect(".o_notification").toHaveCount(0);

    await contains(".o_form_button_save").click();
    expect(".modal").toHaveCount(0);
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Mine");
});

test("conflict: saving asks first, and can save mine anyway", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });

    // Changed on the server since the last check: the save itself notices.
    saveAsOtherUser("partner", 1, { name: "Theirs" });
    await contains(".o_form_button_save").click();

    expect(".modal").toHaveCount(1);
    expect(".modal").toHaveText(/Rohit changed this record/);
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Theirs");

    await contains(".modal button:contains(Save mine anyway)").click();
    expect(".modal").toHaveCount(0);
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Mine");
});

test("conflict: record deleted while editing shows a warning, text kept", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });
    document.activeElement.blur();

    MockServer.env["partner"].unlink([1]);
    await refreshNow();

    expect(".o_field_widget[name=name] input").toHaveValue("Mine");
    expect(".o_notification:has(.bg-warning)").toHaveCount(1);
    expect(".o_notification").toHaveText(/This record was deleted, or you can no longer access it/);
    expect(".o_notification .o_notification_buttons button").toHaveCount(0);
});

test("notify: list shows records new in the view", async () => {
    enableAutoRefresh();
    await mountView({ type: "list", resModel: "partner", arch: `<list><field name="name"/></list>` });

    MockServer.env["partner"].create({ name: "Foxtrot" });
    await refreshNow();

    expect(".o_notification").toHaveText(/New in this view: Foxtrot/);
});

test("conflict: Keep mine and save saves at once when nobody saved again", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });
    document.activeElement.blur();

    saveAsOtherUser("partner", 1, { name: "Theirs" });
    await refreshNow();
    await contains(".o_notification button:contains(Keep mine and save)").click();
    await animationFrame();

    expect(".modal").toHaveCount(0);
    expect(".o_notification:has(.bg-warning)").toHaveCount(0);
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Mine");
});

test("conflict: Keep mine and save asks again if someone saved after the warning", async () => {
    enableAutoRefresh();
    await mountView({ type: "form", resModel: "partner", resId: 1 });
    await contains(".o_field_widget[name=name] input").edit("Mine", { confirm: "blur" });
    document.activeElement.blur();

    saveAsOtherUser("partner", 1, { name: "Theirs" });
    await refreshNow();
    expect(".o_notification").toHaveText(/Name: Alpha → Theirs/);

    // A second save by someone else before the next check.
    saveAsOtherUser("partner", 1, { name: "Theirs again" });
    await contains(".o_notification button:contains(Keep mine and save)").click();
    await animationFrame();

    expect(".modal").toHaveCount(1);
    expect(".modal").toHaveText(/Theirs again/);
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Theirs again");

    await contains(".modal button:contains(Save mine anyway)").click();
    expect(MockServer.env["partner"].read([1], ["name"])[0].name).toBe("Mine");
});
