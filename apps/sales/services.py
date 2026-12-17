from django.db import transaction

from .models import Contact, Customer, Invoice, Lead, Opportunity, Payment


class LeadNotConvertible(Exception):
    pass


@transaction.atomic
def convert_lead(lead, *, fallback_owner, customer, new_customer_name,
                 title, expected_value, expected_close_date):
    """Turn a lead into (customer +) contact + opportunity, all or nothing."""
    # Lock the lead row so two people can't convert it at the same time.
    lead = Lead.objects.select_for_update().get(pk=lead.pk)
    if lead.status in (Lead.Status.CONVERTED, Lead.Status.LOST):
        raise LeadNotConvertible(f"This lead is already {lead.get_status_display().lower()}.")

    owner = lead.owner or fallback_owner
    if customer is None:
        customer = Customer.objects.create(
            name=new_customer_name.strip(),
            email=lead.email,
            phone=lead.phone,
            status=Customer.Status.PROSPECT,
            owner=owner,
        )
    Contact.objects.create(
        customer=customer,
        first_name=lead.first_name,
        last_name=lead.last_name,
        email=lead.email,
        phone=lead.phone,
        is_primary=not customer.contacts.exists(),
    )
    opportunity = Opportunity.objects.create(
        title=title,
        customer=customer,
        expected_value=expected_value,
        expected_close_date=expected_close_date,
        owner=owner,
        source_lead=lead,
    )
    lead.status = Lead.Status.CONVERTED
    lead.save()
    return opportunity


class PaymentRefused(Exception):
    pass


@transaction.atomic
def record_payment(invoice, *, amount, recorded_by, paid_on=None, method=Payment.Method.BANK_TRANSFER,
                   reference=""):
    """Record money received and move the invoice's status. The only way to add a payment."""
    # Lock the invoice so two people can't both pay off the same balance.
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == Invoice.Status.VOID:
        raise PaymentRefused("This invoice is void, so it can't take payments.")
    if amount <= 0:
        raise PaymentRefused("A payment must be more than zero.")
    balance = invoice.balance
    if amount > balance:
        raise PaymentRefused(f"That is more than the {balance} still owed.")

    extra = {"paid_on": paid_on} if paid_on else {}
    payment = Payment.objects.create(
        invoice=invoice, amount=amount, method=method, reference=reference,
        recorded_by=recorded_by, **extra,
    )
    invoice.status = Invoice.Status.PAID if amount == balance else Invoice.Status.PARTLY_PAID
    invoice.save()
    return payment
