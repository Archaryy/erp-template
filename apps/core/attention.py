"""What needs doing, for the top of the dashboard. Uses the figures the dashboard already looked up."""
from django.urls import reverse


def _line(count, one, many, page, *, late=False, query="", amount=None):
    return {"count": count, "text": one if count == 1 else many, "url": reverse(page) + query, "late": late, "amount": amount}


def todo(stats):
    """Late things first. Every line leads to exactly the records it counts."""
    hrd, sales, stock = (stats.get(f"{name}_stats", {}) for name in ("hrd", "sales", "stock"))
    invoices = sales.get("invoices", {})
    lines = [
        _line(invoices.get("overdue_count", 0), "overdue invoice", "overdue invoices", "sales:invoice_list",
              late=True, query="?status=overdue", amount=invoices.get("overdue")),
        _line(stats.get("accounting_stats", {}).get("overdue", 0), "overdue bill to pay", "overdue bills to pay",
              "accounting:expense_list", late=True, query="?status=overdue"),
        _line(stats.get("purchasing_stats", {}).get("late", 0), "late delivery from a supplier", "late deliveries from suppliers",
              "purchasing:order_list", late=True, query="?status=late"),
        _line(stock.get("low", 0), "product low or out of stock", "products low or out of stock", "stock:item_list",
              late=True, query="?low=1"),
        _line(stock.get("to_deliver", 0), "order to deliver", "orders to deliver", "sales:order_list", query="?status=to_deliver"),
        _line(hrd.get("to_approve", 0), "leave request to decide on", "leave requests to decide on", "hrd:leave_approvals"),
        _line(hrd.get("draft_payslips", 0), "draft payslip to publish", "draft payslips to publish", "hrd:payslip_list", query="?status=draft"),
    ]
    return [line for line in lines if line["count"]]
