# Adding a module

Every module (HRD, Sales, Marketing, Stock, Purchasing, Accounting) follows the same recipe. Use `apps/stock` as the smallest worked example. Below, the new module is called **inventory**.

## 1. Create the app

```powershell
mkdir apps\inventory
python manage.py startapp inventory apps\inventory
```

In `apps/inventory/apps.py` set `name = "apps.inventory"`. Then register it in `config/settings.py` (`INSTALLED_APPS`) and mount its URLs in `config/urls.py`:

```python
path("inventory/", include("apps.inventory.urls")),
```

Give its `urls.py` an `app_name = "inventory"` and add the module to `MODULES` in `apps/core/modules.py`, so it gets an on/off switch in Company settings. A test fails until you do. When it is off, every page under that `app_name` answers 404.

## 2. Models, then migrate

Write models in `models.py`, then `python manage.py makemigrations inventory` and `python manage.py migrate`. Django creates four keys per model automatically (`add_`, `change_`, `delete_`, `view_`). If some people should see only their own records, add a custom key to the model's `Meta.permissions`, for example `("view_all_item", "Can see every item, not only their own")`.

For "today", use `timezone.localdate()` (also as a `DateField` default), never `date.today()`: it follows the company's timezone. A test fails if you forget.

## 3. The module's access key

In `apps/core/models.py`, add `("access_inventory", "Can open the Inventory module")` to the permissions list, then `makemigrations core` and `migrate`. This key decides whether the dashboard shows the module at all.

## 4. Roles

In `apps/core/management/commands/seed_roles.py`:
- define `INVENTORY_VIEW`, `INVENTORY_EDIT`, `INVENTORY_ALL` the way the other modules do,
- add them (and `core.access_inventory`) to the roles that should have them.

Run `python manage.py seed_roles` (safe to repeat). A typo in a key now stops with a message naming the key. It adds what is new in your lists and keeps what admins changed on the Roles page; `--reset` puts everything back.

Then add the module to `ROWS` in `apps/core/role_keys.py`: one `Row` per kind of record, with its keys in plain words and its list page. The first key of a row is the one for seeing the record. These are the boxes on the Roles page, and they decide where the dashboard card leads. List only keys your code checks: a test fails when a key has no box, or a box does nothing. Give a row a `warning` when its keys are sensitive, like pay.

To list the people who hold a key (a dropdown, a message), use `people_with("app.key")` or `holds("app.key")` from `apps/core/notifications.py`, never your own query on groups: they also count extra access that one person has for a while.

## 5. Row rules

If a role should only see its own records, put the rule in one place, `apps/inventory/rules.py`, as `visible_items(user)`, and use it in **every** view and in the dashboard. See `apps/sales/rules.py`. A record someone else owns must answer **404**, not 403, so its existence is not revealed.

## 6. Views, URLs, templates

- Protect every view with `@login_required` and `@permission_required("inventory.view_item", raise_exception=True)`.
- Lists: use `paginate(request, queryset)` and `keep_filters(request)` from `apps/core/pagination.py` and include `components/_pager.html`. Give the queryset an explicit `.order_by(...)`.
- Forms: extend with `components/_form_card.html`. Empty tables: `components/_empty_row.html`.
- Destructive or state-changing actions are **POST only**.

## 7. Audit log

In `apps/inventory/apps.py`:

```python
def ready(self):
    from apps.core import audit
    audit.register(self.get_model("Item"))
```

There is a test that fails if a model is left unregistered. For private figures, register the model on its own line with `hide={"field"}`: the log then shows that the field changed, but not its value.

To tell someone about an event, call `notify(user, "text", url)` from `apps/core/notifications.py` inside the same transaction as the change. It does nothing when the person has no login.

To let people attach files to a model, call `attachments.allow(...)` in the same `ready()` (see the top of `apps/core/attachments.py`) and put `{% load attachment_tags %}{% attachments record %}` on its page. Downloads always go through a permission check.

For a button that is hard to undo (delete, void, reject), add `data-confirm="Your question?"` to its `<form>`, or to one `<button>` when the form has several. The browser asks before sending. On an `hx-post` form use `hx-confirm` instead.

For a "Download CSV" button, return `csv_tools.export(name, columns, queryset)` from the list view when `?export=csv` is in the address, after the row rules and filters (see `employee_list`). For importing, subclass `csv_tools.Importer` (see `apps/hrd/imports.py`) and register it in `ready()`.

## 8. Dashboard card

Add a block for the module in `apps/core/views.py` (`dashboard`) guarded by `on["inventory"] and request.user.has_perm("inventory.view_item")`, and a section in `templates/core/dashboard.html` inside `{% if cards.inventory %}` that links to `{% url cards.inventory %}`. Something that must be acted on (late, low, waiting) gets a line in `apps/core/attention.py`. Show figures only when they are there: with roles made in the browser, someone may open one page of a module and not another.

## 9. Tests

Write them as you go: a happy path, a "wrong role gets 403", a "someone else's record gets 404", and one for each rule you added. Run `python manage.py test`.

## 10. Demo data (optional)

Extend `apps/core/management/commands/seed_demo.py` so a new clone has something to look at.

## Checklist

- [ ] `INSTALLED_APPS` and `config/urls.py`
- [ ] An entry in `MODULES` (`apps/core/modules.py`)
- [ ] Models + migration
- [ ] `access_inventory` key
- [ ] Roles in `seed_roles.py`, boxes in `role_keys.py`
- [ ] Row rules in `rules.py`, used everywhere
- [ ] Every view has a permission check
- [ ] `audit.register(...)`
- [ ] Dashboard card
- [ ] Tests green
