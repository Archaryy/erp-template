from .models import Customer, Invoice, Lead, Opportunity, Order, Quote


def _owned(model, user, see_all_key):
    """Row rule: holders of the 'see all' key see every record, others only their own."""
    records = model.objects.all()
    if user.has_perm(see_all_key):
        return records
    return records.filter(owner=user)


def visible_customers(user):
    return _owned(Customer, user, "sales.view_all_customer")


def visible_leads(user):
    return _owned(Lead, user, "sales.view_all_lead")


def visible_opportunities(user):
    return _owned(Opportunity, user, "sales.view_all_opportunity")

def visible_quotes(user):
    return _owned(Quote, user, "sales.view_all_quote")


def visible_orders(user):
    return _owned(Order, user, "sales.view_all_order")


def visible_invoices(user):
    return _owned(Invoice, user, "sales.view_all_invoice")

# Where may an opportunity go next? You can't jump from Qualification straight to Won.
STAGE_MOVES = {
    "qualification": [("proposal", "Proposal →"), ("lost", "Lost ✗")],
    "proposal": [("qualification", "← Qualification"), ("negotiation", "Negotiation →"), ("lost", "Lost ✗")],
    "negotiation": [("proposal", "← Proposal"), ("won", "Won ✓"), ("lost", "Lost ✗")],
    "won": [("negotiation", "Reopen")],
    "lost": [("qualification", "Reopen")],
}


def allowed_targets(stage):
    return [target for target, _label in STAGE_MOVES.get(stage, [])]

# A quote's life: draft -> sent -> accepted / rejected. Only drafts can be edited.
QUOTE_ACTIONS = {
    "draft": [("sent", "Mark as sent")],
    "sent": [("accepted", "Customer accepted"), ("rejected", "Customer rejected"),
             ("draft", "Recall to draft")],
    "accepted": [],
    "rejected": [("draft", "Reopen as draft")],
}


def allowed_quote_targets(status):
    return [target for target, _label in QUOTE_ACTIONS.get(status, [])]