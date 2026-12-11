# ERP Template

A generic, reusable ERP starter for any company: HRD, Sales and Marketing modules on a shared core with roles and permissions. Built with Django, HTMX and Tailwind.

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

Open http://127.0.0.1:8000 and log in.

On Mac or Linux, activate with `source .venv/bin/activate` and use `python3`.

## What's built so far

- Login, logout, role-based dashboard
- Roles: Super Admin, Company Admin, HR Manager, HR Staff, Sales Manager, Sales Rep, Marketing Manager, Marketing Staff, Finance, Employee
- Company settings
- User management (create, edit, assign role)
- Audit log (who changed what, when)
- HRD: departments, positions, employees (search and filters), leave types, leave requests with manager/HR approval
- Self-service: "My leave" and "My profile" for every employee
- Sales: customers and contacts, with an owner. Reps see only their own customers; managers see all

## Run the tests

```powershell
python manage.py test
```

## Configuration

Set these environment variables in production:

| Variable | Meaning |
|---|---|
| `DJANGO_SECRET_KEY` | Long random secret. Never commit it. |
| `DJANGO_DEBUG` | `0` in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames |

## Plan

See [PLAN.md](PLAN.md) for the roadmap.