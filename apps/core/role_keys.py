"""What the Roles page can switch on and off, in plain words.

One Row per kind of record. The first key of a row is "seeing it": every other key in the row needs it.
Only keys that really do something are listed (a test compares this file with the code, both ways).
The core.access_* keys are not listed: a role gets one by itself as soon as it may do anything in that module."""
from dataclasses import dataclass

from . import modules


@dataclass(frozen=True)
class Row:
    label: str
    keys: tuple        # (("app.key", "what it allows"), ...)
    page: str = ""     # the list page that opens with the first key
    warning: str = ""  # giving one of these keys has to be confirmed


PAY = "see or change everyone's pay"
ADMIN = "manage every login and role, so they can give themselves anything"

ROWS = {  # module -> its rows. The first page a role may open is where the dashboard card leads.
    "hrd": (
        Row("Employees", (("hrd.view_employee", "View"), ("hrd.add_employee", "Add and import"), ("hrd.change_employee", "Edit, attach files"),
                          ("hrd.create_employee_login", "Create logins, change roles")), "hrd:employee_list"),
        Row("Departments", (("hrd.view_department", "View"), ("hrd.add_department", "Add"), ("hrd.change_department", "Edit")), "hrd:department_list"),
        Row("Positions", (("hrd.view_position", "View"), ("hrd.add_position", "Add"), ("hrd.change_position", "Edit")), "hrd:position_list"),
        Row("Leave requests", (("hrd.view_leaverequest", "View everyone's"), ("hrd.approve_leaverequest", "Approve, reject, cancel")), "hrd:leave_all"),
        Row("Leave types", (("hrd.view_leavetype", "View"), ("hrd.add_leavetype", "Add"), ("hrd.change_leavetype", "Edit")), "hrd:leavetype_list"),
        Row("Attendance", (("hrd.view_all_attendance", "View everyone's"), ("hrd.add_attendance", "Add a missing day"),
                           ("hrd.change_attendance", "Correct")), "hrd:attendance_day"),
        Row("Payslips", (("hrd.view_all_payslips", "View everyone's"), ("hrd.add_payslip", "Add"), ("hrd.change_payslip", "Edit and publish"),
                         ("hrd.delete_payslip", "Delete drafts")), "hrd:payslip_list", warning=PAY),
        Row("Job openings", (("hrd.view_jobopening", "View"), ("hrd.add_jobopening", "Add"), ("hrd.change_jobopening", "Edit")), "hrd:opening_list"),
        Row("Candidates", (("hrd.view_candidate", "View"), ("hrd.add_candidate", "Add"), ("hrd.change_candidate", "Edit, move, hire"))),
    ),
    "sales": (
        Row("Customers", (("sales.view_customer", "View own"), ("sales.view_all_customer", "View everyone's"), ("sales.add_customer", "Add and import"),
                          ("sales.change_customer", "Edit"), ("sales.add_contact", "Add contacts"), ("sales.change_contact", "Edit contacts")),
            "sales:customer_list"),
        Row("Leads", (("sales.view_lead", "View own"), ("sales.view_all_lead", "View everyone's"), ("sales.add_lead", "Add"),
                      ("sales.change_lead", "Edit")), "sales:lead_list"),
        Row("Deals", (("sales.view_opportunity", "View own"), ("sales.view_all_opportunity", "View everyone's"), ("sales.add_opportunity", "Add"),
                      ("sales.change_opportunity", "Edit and move")), "sales:opportunity_board"),
        Row("Quotes", (("sales.view_quote", "View own"), ("sales.view_all_quote", "View everyone's"), ("sales.add_quote", "Add"),
                       ("sales.change_quote", "Edit, send, accept")), "sales:quote_list"),
        Row("Orders", (("sales.view_order", "View own"), ("sales.view_all_order", "View everyone's"), ("sales.add_order", "Make from a quote"),
                       ("sales.change_order", "Change date, cancel, close"),
                       ("sales.add_delivery", "Deliver"), ("sales.undo_delivery", "Undo a delivery")), "sales:order_list"),
        Row("Invoices", (("sales.view_invoice", "View own"), ("sales.view_all_invoice", "View everyone's"), ("sales.add_invoice", "Make from a quote"),
                         ("sales.change_invoice", "Void"),
                         ("sales.add_payment", "Record and reverse payments")), "sales:invoice_list"),
        Row("Price list", (("sales.view_product", "View"), ("sales.add_product", "Add"), ("sales.change_product", "Edit")), "sales:product_list"),
    ),
    "marketing": (
        Row("Campaigns", (("marketing.view_campaign", "View"), ("marketing.add_campaign", "Add"),
                          ("marketing.change_campaign", "Edit, enquiry form")), "marketing:campaign_list"),
        Row("Content", (("marketing.view_contentitem", "View"), ("marketing.add_contentitem", "Add"),
                        ("marketing.change_contentitem", "Edit")), "marketing:content_calendar"),
    ),
    "stock": (
        Row("Products in stock", (("stock.view_stockitem", "View"), ("stock.add_stockitem", "Start counting a product"), ("stock.change_stockitem", "Edit minimum"),
                                  ("stock.delete_stockitem", "Stop counting (no entries yet)"), ("stock.add_stockmovement", "Stock in and out"),
                                  ("stock.correct_stock", "Correct a count, reverse")), "stock:item_list"),
        Row("Stock entries", (("stock.view_stockmovement", "View"),), "stock:movement_list"),
    ),
    "purchasing": (
        Row("Purchase orders", (("purchasing.view_purchaseorder", "View"), ("purchasing.add_purchaseorder", "Add"),
                                ("purchasing.change_purchaseorder", "Edit, place, cancel, close"), ("purchasing.add_receipt", "Receive goods"),
                                ("purchasing.undo_receipt", "Undo goods received")), "purchasing:order_list"),
        Row("Suppliers", (("purchasing.view_supplier", "View"), ("purchasing.add_supplier", "Add"),
                          ("purchasing.change_supplier", "Edit")), "purchasing:supplier_list"),
    ),
    "accounting": (
        Row("Expenses", (("accounting.view_expense", "View"), ("accounting.add_expense", "Add"), ("accounting.change_expense", "Void"),
                         ("accounting.add_expensepayment", "Record and reverse payments")), "accounting:expense_list"),
        Row("Yearly report", (("accounting.view_report", "View"),), "accounting:report"),
        Row("Expense categories", (("accounting.view_expensecategory", "View"), ("accounting.add_expensecategory", "Add"),
                                   ("accounting.change_expensecategory", "Edit")), "accounting:category_list"),
    ),
    "admin": (
        Row("Users, roles, settings, audit log", (("core.manage_users", "Manage"),), warning=ADMIN),
    ),
}

# key -> a key from another row it cannot work without
ALSO_NEEDS = {
    "hrd.view_candidate": "hrd.view_jobopening",  # candidates are listed on the page of their opening
    "sales.add_order": "sales.view_quote",        # both buttons are on the page of an accepted quote
    "sales.add_invoice": "sales.view_quote",
}

ALL_ROWS = [row for rows in ROWS.values() for row in rows]
LABELS = {key: f"{row.label}: {word}" for row in ALL_ROWS for key, word in row.keys}
KEYS = frozenset(LABELS)
WARNINGS = {key: row.warning for row in ALL_ROWS if row.warning for key, _word in row.keys}


def access_key(module):
    return f"core.access_{module}"


ACCESS_KEYS = {access_key(module): module for module in modules.MODULES}


def complete(ticked):
    """The ticked keys plus what they cannot work without: seeing the record, and opening the module."""
    keys = set(ticked)
    for row in ALL_ROWS:
        if keys & {key for key, _word in row.keys}:
            keys.add(row.keys[0][0])
    keys |= {needed for key, needed in ALSO_NEEDS.items() if key in keys}
    return keys | {access_key(module) for module in modules.MODULES if keys & {key for row in ROWS[module] for key, _word in row.keys}}


def warnings(keys):
    """What must be confirmed before these keys are given, in plain words, each once."""
    return list(dict.fromkeys(WARNINGS[key] for key in sorted(keys) if key in WARNINGS))


def first_pages(user, on):
    """{"sales": "sales:lead_list", ...}: per module that is on, the first page this person may open."""
    pages = {}
    for module in modules.MODULES:
        if on[module] and user.has_perm(access_key(module)):
            for row in ROWS[module]:
                if row.page and user.has_perm(row.keys[0][0]):
                    pages[module] = row.page
                    break
    return pages
