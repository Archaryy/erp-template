# ERP Template

[![Tests](https://github.com/Archaryy/erp-template/actions/workflows/tests.yml/badge.svg)](https://github.com/Archaryy/erp-template/actions/workflows/tests.yml)

A generic, reusable ERP starter for any company: people, sales, marketing, stock, purchasing and a simple yearly result, on a shared **Core** (users, roles, audit log, company settings). Built with Django, HTMX and Tailwind. No external services, no CDN: it runs fully offline.

![The demo: pick a role and look around](docs/screenshots/demo-roles.png)

| | |
|---|---|
| ![Dashboard that starts with what needs attention](docs/screenshots/dashboard.png) **Dashboard:** starts with what needs attention | ![Pipeline board with deals per stage](docs/screenshots/pipeline.png) **Pipeline:** deals per stage |
| ![Invoice with a part payment](docs/screenshots/invoice.png) **Invoices:** part payments, printable | ![Tick boxes for what a role may do](docs/screenshots/role-editor.png) **Roles:** change what a role may do, in the browser |

## What it is and why it is built this way

A portfolio project about a common problem: a small company outgrows its spreadsheets, but a big ERP is too much. The aim is a small, readable base that covers the daily work and that a developer can extend.

- **The rules are in one place.** Business rules live in `services.py` per module, not in the pages, so every screen follows the same ones.
- **You only see what is yours.** Permissions are checked on the server for every page. Someone else's record answers "not found", so nobody can even tell that it exists.
- **Money and stock are never edited afterwards.** A mistake gets a second, opposite entry, so the history always adds up.
- **Everything leaves a trail.** The audit log records who changed what, and a test fails if a new model forgets to join in.
- **Two people at once is normal.** Records are locked while they change, so two clicks at the same moment cannot sell the last item twice.
- **Tested on every push.** About 600 automated tests run on SQLite and PostgreSQL, and the Docker setup is started for real.

**Not included on purpose:** a general ledger, tax rules for one country, and payroll calculation. Those differ per company and country.

It is meant to be cloned, then customised for a real organisation. See [docs/ADDING_A_MODULE.md](docs/ADDING_A_MODULE.md) for how to add your own module.

## Quickstart (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_roles
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000 and log in with the superuser. The first time, a short setup wizard asks for the company name, currency, timezone, logo and the modules you use. You can change all of it later under Settings.

On Mac or Linux, activate with `source .venv/bin/activate` and use `python3`.

### Try it with demo data

```powershell
python manage.py seed_demo                 # 16 employees, leave, attendance, payslips, recruitment, plus sample customers, leads, deals, campaigns, quotes, orders, invoices, stock, purchase orders and expenses
python manage.py seed_demo --with-logins   # also creates one login per role (development only)
```

`--with-logins` refuses to run when `DJANGO_DEBUG=0`. Demo logins use the password `demo-pass-123`:
`budi.santoso` (Company Admin), `siti.rahma` (HR Manager), `dewi.lestari` (HR Staff), `agus.wijaya` (Sales Manager), `rina.wulandari` (Sales Rep), `maya.putri` (Marketing Manager), `citra.anggraini` (Marketing Staff), `rudi.hartono` (Finance), `lina.kusuma` (Stock Manager), `hendra.gunawan` (Stock Staff), `yuni.marlina` (Buyer).

## What's inside

**Core**
- Login, logout, password change (forced at first login when someone else chose the password), a tab per module you may open, and a dashboard that starts with what needs attention
- Roles (Django groups) seeded by `seed_roles`, enforced with permission keys; admins can change what a role may do and make their own roles in the browser (Users, then Roles)
- Extra access for one person on top of their role, with a reason and an end date; it stops by itself
- User management, company settings (name, currency, timezone, fiscal year, logo, top bar colour, which modules are in use); HR can change an employee's role from their page, but never to or from an admin role; an employee who leaves loses their login; the last admin cannot be locked out
- Notifications: a bell with your unread messages (new leave requests for approvers, leave decisions, new payslips)
- CSV: download any main list (employees, customers, leads, attendance report); import employees and customers with a preview
- Attachments: files on records (employee documents, candidate CVs), private and permission-checked
- Audit log: who changed what and when, with search and filters

**HRD**: departments, positions (with a "manager level" flag), employees, leave types, leave requests with manager/HR approval (HR can cancel approved leave, with a reason, and chooses per leave type whether asking for too many days is blocked or only gives a warning), attendance (check in and out, daily list, monthly report, HR corrections with a reason), payslips (HR drafts and publishes with the month's attendance in view, employees see their own), job openings with candidates and hiring stages, and one button to turn a hire into an employee (candidates are visible to HR only), "My leave", "My attendance" and "My profile" self-service.

**Sales**: customers and contacts, price list, leads, opportunities on a pipeline board (HTMX), quotes with line items and tax, orders and invoices from accepted quotes, deliveries in parts with a printable delivery note, and payments (part payments, reversals, overdue totals, void). Reps see only their own records; managers see all.

**Marketing**: campaigns with results, a content calendar, and an optional **public enquiry form** per campaign that creates leads (off by default; signed timestamp, honeypot, per-IP rate limit, unguessable link).

**Stock**: stock levels for the products you choose, with stock in, stock out and count corrections. The level is always the sum of its entries, never goes below zero, and mistakes are reversed instead of edited. A minimum per product, with a message to stock managers when it runs low.

**Purchasing**: suppliers and purchase orders with prices and tax, printable for the supplier. Goods are received in one or more deliveries and go straight into stock; a mistaken delivery can be undone. Late orders stand out.

**Accounting**: supplier bills and other expenses with categories, part payments, reversals and scanned receipts, and a yearly report of income minus expenses per month (billed or cash, any fiscal year). A simple overview, not official bookkeeping: no ledger, no tax rules.

Every list is paginated and searchable; pages work on a phone (collapsing menu, scrollable tables). Steps that are hard to undo ask "Are you sure?" first.

## Roles

| Role | Can do |
|---|---|
| Super Admin | Everything, including user management |
| Company Admin | Read-only view of every module |
| HR Manager | Full HRD including payslips, approves leave, creates employee logins |
| HR Staff | Add and edit HRD records, no access to payslips |
| Sales Manager | Full Sales, sees every rep's records, reads Marketing and Stock |
| Sales Rep | Own customers, leads, deals, quotes, orders and invoices only; reads the price list and stock levels |
| Marketing Manager | Full Marketing; own customers, leads, deals and quotes in Sales |
| Marketing Staff | Add and edit campaigns and content |
| Finance | Sees every module; creates invoices, records payments, enters and pays expenses, sees the yearly report |
| Stock Manager | Full Stock: chooses what is counted, corrects counts, reverses entries; receives purchased goods, delivers orders and can undo both |
| Stock Staff | Stock in and out, receiving purchased goods and delivering orders (without prices), no corrections |
| Buyer | Suppliers and purchase orders, but does not receive the goods; reads stock levels |
| Employee | Only their own pages: "My leave", "My attendance", "My payslips" and "My profile" |

This is the standard. Admins can change it per role, or add roles, under Users > Roles. `seed_roles` keeps those changes and only passes on what is new in the template; `seed_roles --reset` puts the built-in roles back.

The standard lives in `apps/core/management/commands/seed_roles.py`, the boxes on the Roles page in `apps/core/role_keys.py`.

## Run the tests

```powershell
python manage.py test
```

## Styling (Tailwind)

Why it looks the way it does: [DESIGN.md](DESIGN.md). The colours have names in `tailwind.config.js`, the reusable pieces are in `static_src/input.css`. The font is Public Sans (SIL Open Font License, see `static/fonts/`).

The built stylesheet `static/css/app.css` is committed, so you only need Tailwind if you change templates or `static_src/input.css`. Download the **v3.4.17** standalone CLI into `tools/` (git-ignored) from the Tailwind releases page, then:

```powershell
.\tools\tailwindcss.exe -c tailwind.config.js -i static_src\input.css -o static\css\app.css --minify
```

## Run it on a server

```powershell
python make_env.py              # writes .env with fresh secrets
docker compose up -d --build    # PostgreSQL + the app on http://localhost:8000
```

With a domain (`python make_env.py erp.example.com`) it also sets up HTTPS. With `--demo` it is a public demo: visitors pick a role without a password, and the data starts fresh every night. Updates, backups and settings: [docs/DEPLOYING.md](docs/DEPLOYING.md).

## Configuration

Settings come from environment variables; the defaults are for local development only. See `.env.example`.

| Variable | Meaning |
|---|---|
| `DJANGO_SECRET_KEY` | Long random secret. Never commit it. |
| `DJANGO_DEBUG` | `0` in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames |
| `DJANGO_TIME_ZONE` | Timezone a new install starts with, e.g. `Asia/Jakarta` (default `UTC`). After that, the one in Company settings counts. |
| `DATABASE_URL` | PostgreSQL address. Without it: SQLite |
| `DJANGO_HTTPS`, `DJANGO_BEHIND_PROXY`, `DJANGO_HSTS_SECONDS` | HTTPS on a server, see `.env.example` |
| `DJANGO_DEMO` | `1` = public demo. All data is wiped every night; refuses on a database with real data |
| `DJANGO_EMAIL_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | Mail server for password resets |
| `DJANGO_MEDIA_ROOT` | Folder for uploaded attachments and the company logo (default `media/` in the project). Back it up with the database. |

PowerShell example: `$env:DJANGO_DEBUG = "0"`.

Optional, for the public enquiry form: add `CAPTURE_MAX_PER_HOUR = 5` and `CAPTURE_MIN_SECONDS = 3` to `config/settings.py` to change the limits (those are the defaults). Behind a reverse proxy, set `DJANGO_BEHIND_PROXY=1` so the limit counts per visitor.

## Roadmap

API, Indonesian language. See [CHANGELOG.md](CHANGELOG.md) for what has shipped.

## License

MIT, see [LICENSE](LICENSE).
