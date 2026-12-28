from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import RoleStandard

HRD_MODELS = ["department", "position", "employee", "leavetype", "leaverequest", "attendance", "jobopening"]  # add every new HRD model here
# view_all_attendance: HR-side lists of everyone. Employees see their own through "My attendance".
HRD_VIEW = [f"hrd.view_{m}" for m in HRD_MODELS] + ["hrd.view_all_attendance"]
HRD_EDIT = HRD_VIEW + [f"hrd.{a}_{m}" for m in HRD_MODELS for a in ("add", "change")]
HRD_ALL = HRD_EDIT + [f"hrd.delete_{m}" for m in HRD_MODELS]
# Salary data is deliberately NOT in HRD_MODELS: HR Staff, Finance and Company Admin get none of it.
PAYSLIP_HR = ["hrd.view_all_payslips", "hrd.add_payslip", "hrd.change_payslip", "hrd.delete_payslip"]
# Candidates are private people, not staff: only HR sees them, so they are not in HRD_MODELS either.
CANDIDATE_HR = ["hrd.view_candidate", "hrd.add_candidate", "hrd.change_candidate"]

SALES_MODELS = ["customer", "contact"]  # add every new Sales model here
SALES_VIEW = [f"sales.view_{m}" for m in SALES_MODELS]
SALES_EDIT = SALES_VIEW + [f"sales.{a}_{m}" for m in SALES_MODELS for a in ("add", "change")]
# view_all_customer lifts the row rule: see every customer, not just your own.
SALES_ALL = SALES_EDIT + [f"sales.delete_{m}" for m in SALES_MODELS] + ["sales.view_all_customer"]
# The price list: everyone in Sales can view it, only managers can change it.
PRODUCT_VIEW = ["sales.view_product"]
PRODUCT_ALL = PRODUCT_VIEW + ["sales.add_product", "sales.change_product", "sales.delete_product"]
# The pipeline: leads and opportunities. Reps see their own; the *_all keys lift that.
PIPELINE_MODELS = ["lead", "opportunity"]
PIPELINE_VIEW = [f"sales.view_{m}" for m in PIPELINE_MODELS]
PIPELINE_EDIT = PIPELINE_VIEW + [f"sales.{a}_{m}" for m in PIPELINE_MODELS for a in ("add", "change")]
PIPELINE_SEE_ALL = [f"sales.view_all_{m}" for m in PIPELINE_MODELS]
PIPELINE_ALL = PIPELINE_EDIT + [f"sales.delete_{m}" for m in PIPELINE_MODELS] + PIPELINE_SEE_ALL
# Quotes (their lines are edited together with the quote, so they need no keys of their own).
QUOTE_VIEW = ["sales.view_quote"]
QUOTE_EDIT = QUOTE_VIEW + ["sales.add_quote", "sales.change_quote"]
QUOTE_SEE_ALL = ["sales.view_all_quote"]
QUOTE_ALL = QUOTE_EDIT + ["sales.delete_quote"] + QUOTE_SEE_ALL
# Orders: nobody gets delete (a wrong one is cancelled and stays on record).
ORDER_VIEW = ["sales.view_order"]
ORDER_EDIT = ORDER_VIEW + ["sales.add_order", "sales.change_order"]
ORDER_SEE_ALL = ["sales.view_all_order"]
# Deliveries: the warehouse, or a sales manager where there is none. Whoever delivers sees every order, without prices.
DELIVER = ["core.access_sales"] + ORDER_VIEW + ORDER_SEE_ALL + ["sales.add_delivery"]
DELIVERY_UNDO = ["sales.undo_delivery"]
# Invoices: nobody gets delete (billing records are kept). Payments are Finance's job.
INVOICE_VIEW = ["sales.view_invoice", "sales.view_payment"]
INVOICE_CREATE = INVOICE_VIEW + ["sales.add_invoice"]
INVOICE_SEE_ALL = ["sales.view_all_invoice"]
INVOICE_FINANCE = INVOICE_CREATE + INVOICE_SEE_ALL + ["sales.change_invoice", "sales.add_payment"]
# Marketing: everyone in Marketing sees all campaigns; the level decides who may change them.
MKT_MODELS = ["campaign", "contentitem"]
MKT_VIEW = [f"marketing.view_{m}" for m in MKT_MODELS]
MKT_EDIT = MKT_VIEW + [f"marketing.{a}_{m}" for m in MKT_MODELS for a in ("add", "change")]
MKT_ALL = MKT_EDIT + [f"marketing.delete_{m}" for m in MKT_MODELS]
# Stock: everyone here sees all of it. Movements are never changed or deleted, so nobody gets those keys.
STOCK_VIEW = ["core.access_stock", "stock.view_stockitem", "stock.view_stockmovement"]
STOCK_MOVE = STOCK_VIEW + ["stock.add_stockmovement"]
STOCK_ALL = STOCK_MOVE + ["stock.add_stockitem", "stock.change_stockitem", "stock.delete_stockitem", "stock.correct_stock"]
# Purchasing: who orders goods is not who confirms that they arrived.
PUR_VIEW = ["core.access_purchasing", "purchasing.view_supplier", "purchasing.view_purchaseorder", "purchasing.view_receipt"]
PUR_ORDER = PUR_VIEW + [f"purchasing.{a}_{m}" for m in ("supplier", "purchaseorder") for a in ("add", "change")]
PUR_RECEIVE = PUR_VIEW + ["purchasing.add_receipt"]
PUR_UNDO = ["purchasing.undo_receipt"]
# Accounting: Finance only. Nobody edits or deletes an expense; change_expense is the key to void one.
ACC_VIEW = ["core.access_accounting", "accounting.view_report"] + [f"accounting.view_{m}" for m in ("expense", "expensepayment", "expensecategory")]
ACC_ALL = ACC_VIEW + [
    "accounting.add_expense", "accounting.change_expense", "accounting.add_expensepayment",
    "accounting.add_expensecategory", "accounting.change_expensecategory",
]
# role name -> list of "app.key"
ROLES = {
    "Super Admin": ["core.access_hrd", "core.access_sales", "core.access_marketing", "core.manage_users", "hrd.approve_leaverequest", "hrd.create_employee_login"] + HRD_ALL + PAYSLIP_HR + CANDIDATE_HR + SALES_ALL + PRODUCT_ALL + PIPELINE_ALL + QUOTE_ALL + ORDER_EDIT + ORDER_SEE_ALL + INVOICE_FINANCE + MKT_ALL + STOCK_ALL + PUR_ORDER + PUR_RECEIVE + PUR_UNDO + DELIVER + DELIVERY_UNDO + ACC_ALL,
    "Company Admin": ["core.access_hrd", "core.access_sales", "core.access_marketing"] + HRD_VIEW + SALES_VIEW + ["sales.view_all_customer"] + PRODUCT_VIEW + PIPELINE_VIEW + PIPELINE_SEE_ALL + QUOTE_VIEW + QUOTE_SEE_ALL + ORDER_VIEW + ORDER_SEE_ALL + INVOICE_VIEW + INVOICE_SEE_ALL + MKT_VIEW + STOCK_VIEW + PUR_VIEW + ACC_VIEW,
    "HR Manager": ["core.access_hrd", "hrd.approve_leaverequest", "hrd.create_employee_login"] + HRD_ALL + PAYSLIP_HR + CANDIDATE_HR,
    "HR Staff": ["core.access_hrd"] + HRD_EDIT + CANDIDATE_HR,
    "Sales Manager": ["core.access_sales", "core.access_marketing"] + SALES_ALL + PRODUCT_ALL + PIPELINE_ALL + QUOTE_ALL + ORDER_EDIT + ORDER_SEE_ALL + INVOICE_CREATE + INVOICE_SEE_ALL + MKT_VIEW + STOCK_VIEW + DELIVER,
    # No *_SEE_ALL keys for the next two: they work with their own records only.
    "Sales Rep": ["core.access_sales"] + SALES_EDIT + PRODUCT_VIEW + PIPELINE_EDIT + QUOTE_EDIT + ORDER_EDIT + INVOICE_CREATE + STOCK_VIEW,
    # SALES_EDIT: a quote needs a customer, and converting a lead creates a customer and a contact.
    "Marketing Manager": ["core.access_marketing", "core.access_sales"] + SALES_EDIT + PIPELINE_EDIT + QUOTE_EDIT + MKT_ALL,
    "Marketing Staff": ["core.access_marketing"] + MKT_EDIT,
    "Finance": ["core.access_hrd", "core.access_sales", "core.access_marketing"] + HRD_VIEW + SALES_VIEW + ["sales.view_all_customer"] + PRODUCT_VIEW + PIPELINE_VIEW + PIPELINE_SEE_ALL + QUOTE_VIEW + QUOTE_SEE_ALL + ORDER_VIEW + ORDER_SEE_ALL + INVOICE_FINANCE + MKT_VIEW + STOCK_VIEW + PUR_VIEW + ACC_ALL,
    # Whoever corrects the count is not the one who moves the goods all day.
    "Stock Manager": STOCK_ALL + PUR_RECEIVE + PUR_UNDO + DELIVER + DELIVERY_UNDO,
    "Stock Staff": STOCK_MOVE + PUR_RECEIVE + DELIVER,
    "Buyer": PUR_ORDER + STOCK_VIEW,
    "Employee": [],
}


def keys_of(role):
    """{"sales.view_customer", ...}: what this role may do now."""
    return {f"{app}.{codename}" for app, codename in role.permissions.values_list("content_type__app_label", "codename")}


def find_key(key, role_name):
    app_label, codename = key.split(".")
    try:
        return Permission.objects.get(content_type__app_label=app_label, codename=codename)
    except Permission.DoesNotExist:
        raise CommandError(
            f'Role "{role_name}" lists the key "{key}", but no such permission exists. '
            "Check the spelling, or run `python manage.py migrate` first "
            "(new models create their keys when migrated)."
        )


class Command(BaseCommand):
    help = "Create the built-in roles and give them new keys (safe to run many times). Changes made on the Roles page are kept."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Put every built-in role back to the list in this file.")

    @transaction.atomic
    def handle(self, *args, **options):
        for role_name, keys in ROLES.items():
            role, created = Group.objects.get_or_create(name=role_name)
            standard = RoleStandard.objects.filter(role=role).first()
            if standard and standard.own:
                self.stdout.write(f"{role_name}: skipped, this is a role you made yourself. Rename it to get the built-in one.")
                continue
            listed = set(keys)
            wanted = listed
            if standard and not options["reset"]:
                # Only what changed in this file since last time. The rest stays as it was set on the Roles page.
                before, now = set(standard.keys), keys_of(role)
                wanted = (now - (before - listed)) | (listed - before)
            role.permissions.set([find_key(key, role_name) for key in wanted])
            RoleStandard.objects.update_or_create(role=role, defaults={"keys": sorted(listed)})
            status = "created" if created else "updated" if wanted == listed else "updated, your changes kept"
            self.stdout.write(f"{role_name}: {status} ({len(wanted)} keys)")
