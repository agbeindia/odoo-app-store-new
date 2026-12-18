# Invoice Due Soon Reminder (Odoo 19)

Automatically email customers a few days **before** their invoices are due,
while the invoice is still current, so you get paid on time without chasing.

- **Version:** 19.0.1.0.0 · **License:** LGPL-3 · **Edition:** Community and Enterprise
- **Depends on:** `account`, `mail`

## 1. Installation

1. Copy the `account_invoice_due_reminder` folder into a folder of your `addons_path`.
2. Restart Odoo, activate developer mode and click **Update Apps List**.
3. Search for **Invoice Due Soon Reminder** and click **Install**.

Reminders are **disabled after installation**: nothing is sent until you turn
them on.

## 2. Configuration

**Invoicing → Configuration → Settings → Payment Reminders**

| Setting | Meaning | Default |
|---|---|---|
| Due Soon Reminders | Turn the automatic reminders on or off | Off |
| Send … days before the due date | Size of the reminder window (1–90) | 3 |
| Email Template | Template used for the email (any template on Journal Entry) | *Invoice: Due Soon Reminder* |
| Attach Invoice PDF | Attach the invoice PDF already generated when the invoice was sent or printed | On |

The **Invoices Due Soon** link opens the unpaid customer invoices that fall in
the window.

Make sure the company (or the invoice salesperson) has an email address: it is
used as the sender. The template falls back to the company email when the
salesperson is OdooBot (invoices created automatically).

## 3. How it works

A daily scheduled action, **Invoicing: Send Due Soon Reminders**, emails every
invoice that matches all of the following:

- customer invoice (not credit notes, vendor bills or entries), **posted**;
- **not paid** or **partially paid** (the email shows the amount still due);
- due date between today and today + *N* days;
- the customer has an email address;
- not payable immediately (due date after the invoice date);
- no reminder already sent for a due date that is still today or later.

Each invoice is therefore reminded **once per due date**. If the due date is
moved later after the reminder, a new reminder is sent when the new date comes
into the window.

Every reminder is posted in the invoice chatter (and emailed to the customer,
with a **View Invoice** portal button). The invoice shows **Due Reminder Sent
On** in the *Other Info* tab. Invoices list: filter **Due Reminder Sent** and an
optional column.

One failing invoice never blocks the others: the error is logged and the rest
are sent. Large volumes are processed in batches; if the run is cut short the
cron continues where it stopped.

### Send a reminder now

Select invoices in the list (or open one) → **Actions → Send Due Soon
Reminder**. This ignores the window and the "already reminded" rule. Documents
that cannot be reminded (draft, paid, not a customer invoice, customer without
email) are skipped and counted in the notification. Available to Invoicing
users (Billing) and above.

## 4. Customising the email

Edit **Settings → Technical → Email Templates → Invoice: Due Soon Reminder**,
or create your own template on *Journal Entry* and pick it in the settings.
The template is not overwritten on module upgrade.

To change the time of day, edit **Settings → Technical → Scheduled Actions →
Invoicing: Send Due Soon Reminders** (default: daily, 07:00 server time).

## 5. Limitations

- The due date used is the invoice due date (for invoices with installments
  this is the last installment).
- One reminder before the due date; overdue follow-ups are not part of this
  module.
- Settings are global for all companies; each email uses the invoice's company
  for the sender, layout and language of the customer.

## 6. Tests

```
./odoo-bin --addons-path=addons,<path to odoo_apps> -d <test_db> \
    -i account_invoice_due_reminder --test-tags /account_invoice_due_reminder --stop-after-init
```
