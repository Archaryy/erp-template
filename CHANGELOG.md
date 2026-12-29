# Changelog

## 0.10.0

- **New design**, described in `DESIGN.md`. Every module is now one click away: tabs at the top show where you are, and your own leave, attendance and payslips are under **Me**.
- **The dashboard starts with "Needs attention"**: overdue invoices and bills, late deliveries, low stock, leave to decide on. Each line leads to exactly those records.
- The company colour now also colours the buttons and links. Statuses are labels: green is done, amber is waiting, red is refused.
- Easier to use: stronger text contrast, larger buttons on a phone, clear outlines for keyboard users, and a filtered list that is empty offers to clear the filters. The invoice list can show only overdue invoices, and the payslip list the drafts of all months.
- **Too much leave:** per leave type, HR chooses what happens when someone asks for more days than they have left. *Warn* (the standard): the person must tick "Send it anyway" and the approver sees it in red. *Block*: it cannot be asked for or approved.
- "My leave" also shows the days waiting for approval. Leave that runs into a new year now counts for each year separately; before, all of it counted for the first year.
- **Demo data:** also campaigns, content, leads and deals, so the pipeline and Marketing are no longer empty.
- **Docs:** screenshots and a design summary in the README, and step-by-step instructions for putting a demo online in `docs/DEPLOYING.md`.
- Upgrading from 0.9.0: run `migrate` once. Every leave type starts on *Warn*. No new role keys.

## 0.9.0

- **Public demo mode**, off by default: the login page shows a button per role, no password needed, and every night the data starts fresh with the sample company. Visitors cannot manage users or roles, upload files, change passwords or open the admin site. Set it up with `python make_env.py --demo`, see `docs/DEPLOYING.md`.
- **It cannot wipe real data:** only a database that was empty can become a demo, and on your own computer the demo uses its own file, `demo.sqlite3`.
- **Demo data:** `seed_demo --with-logins` also adds a Company Admin, `budi.santoso`.
- Upgrading from 0.8.0: back up the database, then run `migrate` once. No new role keys.

## 0.8.0

- **Ready for a server:** `python make_env.py` and `docker compose up -d --build` start the whole system with PostgreSQL. With a domain, HTTPS is set up too. See `docs/DEPLOYING.md` for updates and backups. On your own computer nothing changes: SQLite and `runserver`, no new packages.
- **Safe by default:** with `DJANGO_DEBUG=0` the app uses HTTPS and secure cookies only, and refuses to start with a default or short secret key or without its address. Anyone who already runs it with `DJANGO_DEBUG=0` must install `requirements-server.txt` and run `collectstatic`.
- **Two people at the same moment:** while someone saves a quote, payslip, lead, deal, job opening, candidate or campaign, a status change by someone else is no longer undone. This matters on PostgreSQL; SQLite handles one change at a time.
- **Fixed on PostgreSQL:** changing an employee's login role crashed.
- **Enquiry form behind a proxy:** the hourly limit now counts per visitor (`DJANGO_BEHIND_PROXY=1`).
- **Tests on GitHub** also run on PostgreSQL, and build and start the Docker image.
- Upgrading from 0.7.0: no migration and no new role keys. On your own computer there is nothing to do. For a server, see the "Safe by default" line above.

## 0.7.0

- **Roles in the browser:** admins can now open Users, then Roles, and tick what each role may do, in plain words per module. Changes count from the next click. You can also make your own roles, starting empty or as a copy. Built-in roles keep their name and can't be deleted, but have a "Back to the standard" button.
- **Extra access for a while:** on someone's page under Users, an admin can let one person do more than their role, with a reason, a first day and a last day (a year at most). You can tick single boxes or start with the boxes of the role they stand in for. It stops by itself after the last day, or earlier with "Stop now". The person gets a message, the Users list shows who has it, and everything is in the audit log. User management can't be given this way, and access to pay must be confirmed.
- **Safety on the Roles page:** giving a role access to pay or to user management must be confirmed. You can't take away your own right to manage users, so nobody gets locked out. A role someone else changed a moment earlier is not overwritten. Every change is in the audit log.
- **`seed_roles` keeps your changes:** it now only passes on what is new in the template. Until now it put every built-in role back to the list in the file. `python manage.py seed_roles --reset` still does that. Changes made on the Django admin site before this version are put back one last time.
- **Dashboard cards** lead to the first page of a module that a role may open. Stock Manager and Stock Staff get a Sales card that leads to the orders they deliver.
- Upgrading from 0.6.0: back up the database, then run `migrate` and `seed_roles` once.

## 0.6.0

- **New module: Accounting.** One list for supplier bills and other costs (`EXP-2026-0001`), with a category, tax, a due date, attachments and payments. The same invoice number from the same supplier is refused. An expense is never edited: void it with a reason and enter it again. A purchase order has an "Enter the bill" button, and you are warned when the bills add up to more than the order.
- **Yearly report:** income, expenses and result per month and by category, for a fiscal year. Either what was billed (without tax) or the money that really moved. Prints and downloads as CSV. Salaries are not added by themselves, because Finance may not see pay.
- **Fiscal year:** the starting month is back in Company settings and the setup wizard, because the report uses it.
- Accounting is on after updating; it needs Sales. Finance and Super Admin work with it, Company Admin can look.
- **CSV downloads:** negative numbers are now real numbers in Excel, not text.
- **Deliveries:** an order can be delivered in one or more parts, each with a printable delivery note (`DN-2026-0001`, no prices). Counted products leave stock. A delivery booked by mistake can be undone, and stock follows. Orders show what is still to deliver and are marked when late; stopping a partly delivered order closes it. Without the Stock module, deliveries work and no stock changes.
- **Who delivers:** Stock Manager and Stock Staff now see all orders, without prices, and deliver them. Sales Managers can deliver too. The order's owner gets a message.
- **New module: Purchasing.** Suppliers and purchase orders (`PO-2026-0001`): draft, ordered, partly received, received. "Goods received" books what arrived, in parts if needed, and adds counted products to stock. A delivery booked by mistake can be undone, and stock follows. An order can be cancelled, or closed when the rest will never come, with a reason. Late orders are marked.
- **New role: Buyer** (suppliers and purchase orders). Stock Manager and Stock Staff receive the goods, so the person who orders is not the one who confirms the delivery. Company Admin and Finance can look.
- Purchasing is on after updating; switch it off in Company settings if you don't need it. It needs Sales and Stock.
- **Stock entries made by an order** show its number, and can only be undone on that order.
- **New module: Stock.** Choose which products are counted and give each a minimum. Every change is an entry: stock in, stock out, or a count with a reason. The level is the sum of the entries and can't go below zero. A mistake is reversed with a second entry, never edited. Managers get a message when a product runs low.
- **Two new roles:** Stock Manager (everything in Stock) and Stock Staff (stock in and out, no corrections). Company Admin, Finance, Sales Manager and Sales Rep can look.
- Stock is on after updating; switch it off in Company settings if you don't need it. It needs Sales, because it counts the products of the price list.
- **Demo data:** `seed_demo` adds four products with stock, two suppliers and three purchase orders, a partly delivered order and five expenses, and with `--with-logins` a login for each new role.
- Upgrading from 0.5.0: back up the database, then run `migrate` and `seed_roles` once.

## 0.5.0

- **Role fixes:** Sales Reps can now open and work their own leads, deals and quotes, as the README always said; before, those pages refused them. Marketing Managers can now add their own customers, so they can write quotes and convert leads. Both still see only their own records. The "coming soon" cards are gone from the dashboard. Run `seed_roles` after updating.
- **People who leave lose their login:** setting an employee to Resigned or Terminated now turns off their login and ends any open session. HR sees a message about it. The login of an admin, or your own, stays on until an admin turns it off on the Users page. Someone who comes back gets their login back only when an admin turns it on. Run `migrate` after updating: it also turns off the logins of people who left earlier (never an admin's).
- **No admin lockout:** the last login that can manage users can no longer be disabled or lose its admin role.
- **The company timezone now works:** the timezone in Company settings decides what "today" is and how times are shown on every page. Before, it was saved but ignored. It is now picked from a list. `DJANGO_TIME_ZONE` is only the starting value for a new install. When you run `migrate`, a company that never picked a timezone keeps the one its pages already used.
- **Company settings:** the currency must be a 3-letter code. The fiscal year is no longer asked, because nothing uses it yet; a saved value is kept.
- **Cancel approved leave:** anyone with the leave approver key (HR Manager, Super Admin) can now cancel approved leave under "All leave", with a reason. The days count as unused again and the employee gets a message. Before, approved leave could never be undone.
- **Leave decisions no longer overwrite each other:** when a request was cancelled or decided a moment earlier, the second person is told so and nothing changes.
- **Payslips:** net pay can no longer be below zero. The database now also refuses negative amounts and a month not stored as its 1st day. Run `migrate` after updating.
- **Pay is hidden in the audit log:** payslip entries show which figures changed, and by whom, as `***`. `migrate` also hides the figures in older entries, for good.
- **Orders:** an accepted quote can become an order (`SO-2026-0001`) with its own lines and an expected delivery date. An order can be cancelled with a reason; it stays on record and the quote can be ordered again. Orders are optional: a quote can still be invoiced directly. Run `migrate` and `seed_roles` after updating.
- **Invoice a quote again after a void:** voiding an invoice frees its quote, so a corrected invoice can be made. Before, the quote could never be billed again. Invoices now keep their own copy of the lines and tax rate. Run `migrate` after updating; it fills these in for existing invoices.
- **Orders and invoices know about each other:** an order shows the invoice of the same quote and the other way round. Cancelling an order that is already invoiced warns you that the invoice stays open.
- **Demo data:** `seed_demo` now adds orders: two open, one cancelled.
- **Small fixes:** odd values in the page address no longer crash a page. Quote and invoice numbers go on past 9999 in one year. A quantity of 0.01 is accepted. The empty "coming soon" page at `/hrd/` is gone.
- Upgrading from 0.4.0: back up the database, then run `migrate` and `seed_roles` once. `seed_roles` sets the built-in roles back to the list in the file.

## 0.4.0

- **Setup wizard:** on a brand-new install, the first admin login opens four short steps: company details, look (logo and colour, optional), modules, and a checklist (roles in place, other logins) with a Finish button. "Finish later" is allowed; admins see a reminder on the dashboard and come back to the wizard at their next login until it is finished. An install that already exists is marked as set up when you run `migrate`, so it never sees the wizard.
- **Module switches:** Company settings has "Modules in use", with HRD, Sales and Marketing ticked by default. A module that is off disappears from the top bar and the dashboard, and all its pages, imports and attached files answer "not found" for everyone, including admins. The public enquiry form closes with Marketing. Data is kept, so turning a module back on brings it all back. Marketing needs Sales, because its enquiries become Sales leads. Run `migrate` after updating.
- **Branding:** Company settings now take a logo (PNG or JPEG, up to 1 MB) and a top bar colour. The logo shows in the top bar, on the login page and on printed quotes, invoices and payslips. A colour too light for the white top bar text is refused. SVG logos are refused because they can carry scripts. Run `migrate` after updating; the logo is stored in `media/branding/`.
- **First-login password change:** a login made by an admin (Users page) or by HR (with a new employee) gets a temporary password. The person must choose their own before they can open anything else. Admins can also tick "Make them choose a new password at next login" when editing a user. Run `migrate` after updating.
- **Role changes from the employee page:** HR roles that can create logins can now change an employee's role from their page. They cannot give or take away admin roles, or change their own. The person gets a notification.
- **Confirm before risky steps:** cancelling or rejecting leave, accepting a quote, marking a deal lost and turning off a campaign's enquiry form now ask first, like voiding an invoice already did. All "Are you sure?" questions now come from one small script (`static/js/confirm.js`).
- **CSV export and import:** "Download CSV" on the employee, customer and lead lists and the monthly attendance report, keeping the current search and filters and showing only rows you may see. Opens cleanly in Excel. "Import CSV" for employees and customers: upload, see a preview with a problem list per line, then confirm; every row is saved or none. The import reads the same columns as the export, so a file can be edited in Excel and brought back in. Comma or semicolon files both work. No migration needed.
- **Attachments:** upload files to an employee (contracts, IDs) or a candidate (CV), download and delete them. Up to 5 MB; PDF, Word, Excel, images, text and CSV only, and the content must match the file type. Files are never public: every download checks that you may see the record, and employee files are limited to HR roles that can edit employees. Each candidate now has their own page. Run `migrate` after updating; uploads are stored in `media/` (set `DJANGO_MEDIA_ROOT` to move it).
- **Notifications:** a bell in the top bar with the number of unread messages, and a list of your own messages. You are told when your leave is approved or rejected and when a payslip is published. A new leave request goes to the manager of the person asking, or everyone who can approve leave when there is no manager who can log in. Run `migrate` after updating.
- **HR recruitment:** job openings with how many people are needed and a status (open, on hold, closed), search and filter. HR adds and edits them; Finance and Company Admin can view. Each opening has a page with its candidates, who move through applied, interview, offer, hired or rejected. No more people can be hired than the opening needs, and a closed opening is frozen. A hired candidate becomes an employee with one button: the form is filled in from the application and the two records stay linked. Only HR roles and Super Admin see candidates. `seed_demo` adds samples. Run `migrate` and `seed_roles` after updating.
- Upgrading from 0.3.0: run `migrate` and `seed_roles` once. An existing install skips the setup wizard.

## 0.3.0

- **HR attendance:** check in and out from "My attendance", HR daily list and monthly report, corrections and added days with a required reason, "checked in today" on the dashboard. Set `DJANGO_TIME_ZONE` to your company's timezone.
- **HR payslips (payroll-lite):** one payslip per employee per month (base, allowances, deductions, net). HR drafts and publishes; employees see only their own published payslips under "My payslips". Only HR Manager and Super Admin hold the salary keys. The payslip form shows that month's attendance (days and hours, for information only), and the dashboard shows how many drafts are waiting to be published.
- `seed_demo` now also adds payslips: last month published, this month in draft.
- Run `migrate` and `seed_roles` after updating.

## 0.2.0

- **Sales billing:** invoices from accepted quotes (`INV-2026-0001`, due in 30 days, printable), payments with part-payment tracking and no overpaying, voiding unpaid invoices, unpaid and overdue totals on the dashboard, demo billing data.
- Finance can now create invoices and record payments. Run `migrate` and `seed_roles` after updating.
- A wrong payment is reversed with a reason: both entries stay on record.

## 0.1.0

First tagged release: the foundation plus three modules.

- **Core:** roles, user management, company settings, audit log (search and filters), per-role dashboard (pipeline by stage, who is out today, quotes waiting, campaign leads, content due).
- **HRD:** departments, positions with a manager-level flag, employees, leave types, leave requests with approval, self-service pages.
- **Sales:** customers, contacts, price list, leads, opportunities with a pipeline board, quotes with line items and tax, ownership row rules.
- **Marketing:** campaigns with results, content calendar, optional public enquiry form with bot defences.
- **Polish:** CSS and htmx served locally (no CDN), shared template pieces, pagination everywhere, mobile layout, `seed_demo` command, README and "adding a module" guide, GitHub Actions test run.
