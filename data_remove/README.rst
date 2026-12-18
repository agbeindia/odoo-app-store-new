================
Data Remove
================

Administrator tool to remove test/transactional data (sales, purchase,
inventory, accounting, manufacturing, project, POS, etc.) from an Odoo database.

.. warning::

   * Data is deleted directly from the database tables using SQL queries.
   * Deleted data is permanently lost. There is no undo.
   * Take a full database backup before using this module.
   * Intended only for test and training databases.
   * Do not use it on a production database containing real accounting or
     transactional data.

Usage
=====

Only users with the *Administration / Settings* access right can open it.

Go to *Settings > Data Remove*. The dashboard shows one card per kind
of data with the number of records currently in the database:

* **Delete all** empties the category. Its tables can be unchecked: they
  are kept, together with the records of the checked tables they belong to.
* **Filter** deletes only the documents matching a date range, companies and
  statuses (sales, purchase, POS, inventory, accounting, manufacturing,
  expenses, payroll, tasks, quality checks, messages), or the master data
  matching the filters of their list view and their own filters, among which
  "never used" ones: products by category, unit, usage (never used / used in
  documents) and vendors; attributes by display type, variant creation and
  usage by products; bills of materials by product category, operation type,
  usage in manufacturing orders and archived products; quality control points
  by team, test type, operation type, product category and quality checks; the
  chart of accounts by company (alone: everything of the companies; with other
  filters: only the matching accounts), account type and entries. Accounts
  shared with another company are kept. Their lines, moves, payments... go
  with them. A live preview shows how many records will be
  deleted. A filtered cleanup does not restart document numbering.
  *Also delete linked documents* adds the deliveries/receipts and the
  invoices/bills/journal entries of the sales, purchase and POS orders and
  of the expenses; unchecked, they are kept and only lose their link.
* **View records** (the list button of a card, or *View in list* in the
  filter dialog) opens the documents in a regular list view: search, filter
  and group them as usual, select some and use *Action > Delete permanently*.
  The same action is available in the list views of these documents
  everywhere in Odoo (for administrators); it is added when the dashboard is
  opened, so open it once after installing a new app.
* **Delete All Transactional Data** runs the transactional cleanups; some of
  them can be unchecked.

Every delete action asks for confirmation first.

Presets, schedules and history
==============================

* **Save as preset** (filter and delete dialogs) saves a cleanup with its
  filters and options. A filtered preset can keep the selected dates or
  delete only the documents *older than N days* at each run.
* Presets are listed on the dashboard (**Run** / **Edit**) and in *Data Remove >
  Presets*. *Run automatically* runs a preset every N days, weeks or
  months (the "Data Remove: run scheduled presets" scheduled action
  checks every hour). A scheduled preset deletes data without asking for
  confirmation: use it only on test or training databases.
* *Data Remove > History* records every run (dashboard, list view,
  preset or schedule) with its user, date, number of deleted records and full
  result. "Last Result" on the dashboard shows the latest one.

Behaviour
=========

* Every action applies to all companies of the database.
* Each category empties its tables in dependency order (children first).
* Records still used by data that is kept (for example a product used by a
  delivery method, or a journal used by a POS configuration) are kept. The
  "Last Result" lists them with the tables that still use them and, when
  another cleanup empties those tables, which one to run first.
* Technical records that installed apps rely on are never deleted (tip, down
  payment and gift card products, the quality test types of the apps).
* Every table is committed separately; if one table cannot be emptied, it is
  rolled back, logged and the remaining tables are still processed.
* Models of apps that are not installed are skipped.
* Related document sequences restart at 1, including their date ranges
  (journal entry numbers restart on their own once the entries are gone).
* Company dependent values and default values (ir.default) pointing at
  deleted records are removed.
* Messages, activities, followers, ratings, attachments and XML ids left
  without their record are removed after every action. Attachment files are
  removed from the filestore by Odoo's regular garbage collection.
* After "Delete Chart of Accounts", companies left without accounts can
  install a chart of accounts again from *Settings > Accounting > Fiscal
  Localization*.
* "Delete All Chatter Messages" keeps Discuss conversations; they have their
  own "Delete All Discuss Messages" button, which "Remove All" does not run.
* The result of the last run is kept and shown again when the page is
  reopened.
