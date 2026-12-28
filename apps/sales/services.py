from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import modules
from apps.core.notifications import notify
from apps.stock.levels import plain
from apps.stock.models import StockItem, StockMovement
from apps.stock.services import StockRefused, move_stock, reverse_movement

from .models import (
    Contact, Customer, Delivery, DeliveryLine, Invoice, InvoiceLine, Lead, Opportunity, Order, OrderLine, Payment, Quote,
)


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
    _set_status(invoice, paid=invoice.total - balance + amount)
    return payment


def _set_status(invoice, *, paid):
    if paid <= 0:
        invoice.status = Invoice.Status.UNPAID
    elif paid >= invoice.total:
        invoice.status = Invoice.Status.PAID
    else:
        invoice.status = Invoice.Status.PARTLY_PAID
    invoice.save()


@transaction.atomic
def reverse_payment(payment, *, recorded_by, reason):
    """Cancel a payment entered by mistake, keeping both entries on record."""
    invoice = Invoice.objects.select_for_update().get(pk=payment.invoice_id)
    payment = Payment.objects.get(pk=payment.pk)
    reason = reason.strip()
    if not reason:
        raise PaymentRefused("Say why the payment is being reversed.")
    if payment.reverses_id:
        raise PaymentRefused("That entry is itself a reversal.")
    if Payment.objects.filter(reverses=payment).exists():
        raise PaymentRefused("That payment has already been reversed.")
    entry = Payment.objects.create(
        invoice=invoice, amount=-payment.amount, method=payment.method, reference=payment.reference,
        recorded_by=recorded_by, reverses=payment, reason=reason[:200],
    )
    _set_status(invoice, paid=invoice.amount_paid)
    return entry


PAYMENT_TERMS_DAYS = 30


class InvoiceRefused(Exception):
    pass


@transaction.atomic
def create_invoice(quote):
    """Bill an accepted quote, once (a void invoice doesn't count). Lines and total are copied so they never change."""
    # Lock the quote so a double click can't make two invoices.
    quote = Quote.objects.select_for_update().get(pk=quote.pk)
    if quote.status != Quote.Status.ACCEPTED:
        raise InvoiceRefused("Only an accepted quote can be invoiced.")
    if quote.invoices.exclude(status=Invoice.Status.VOID).exists():
        raise InvoiceRefused("This quote already has an invoice.")
    if quote.total <= 0:
        raise InvoiceRefused("This quote's total is zero, so there is nothing to bill.")
    today = timezone.localdate()
    invoice = Invoice.objects.create(
        customer=quote.customer,
        quote=quote,
        tax_rate=quote.tax_rate,
        total=quote.total,
        owner=quote.owner,
        issue_date=today,
        due_date=today + timedelta(days=PAYMENT_TERMS_DAYS),
    )
    _copy_lines(quote, InvoiceLine, invoice=invoice)
    return invoice


def _copy_lines(quote, line_model, **parent):
    for line in quote.lines.all():
        line_model.objects.create(
            product=line.product, description=line.description,
            quantity=line.quantity, unit_price=line.unit_price, **parent,
        )


@transaction.atomic
def void_invoice(invoice):
    """Cancel an invoice that should never have been sent. Final, and only before any money."""
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == Invoice.Status.VOID:
        raise InvoiceRefused("This invoice is already void.")
    if invoice.amount_paid:
        raise InvoiceRefused("Money has been received on this invoice, so it can't be voided.")
    invoice.status = Invoice.Status.VOID
    invoice.save()
    return invoice


class OrderRefused(Exception):
    pass


@transaction.atomic
def create_order(quote):
    """Turn an accepted quote into an order, once (a cancelled order doesn't count)."""
    # Lock the quote so a double click can't make two orders.
    quote = Quote.objects.select_for_update().get(pk=quote.pk)
    if quote.status != Quote.Status.ACCEPTED:
        raise OrderRefused("Only an accepted quote can become an order.")
    if quote.orders.exclude(status=Order.Status.CANCELLED).exists():
        raise OrderRefused("This quote already has an order.")
    if not quote.lines.exists():
        raise OrderRefused("This quote has no lines, so there is nothing to order.")
    order = Order.objects.create(quote=quote, owner=quote.owner)
    _copy_lines(quote, OrderLine, order=order)
    return order


@transaction.atomic
def set_expected_date(order, expected_date):
    """The one thing about an order that may change, and only while something is still to be delivered."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not order.is_waiting:
        raise OrderRefused(f"This order is {order.get_status_display().lower()}, so it can't be changed.")
    order.expected_date = expected_date
    order.save()
    return order


@transaction.atomic
def cancel_order(order, *, cancelled_by, reason):
    """Stop an order. Final. Cancelled when nothing was delivered, and then the quote can be ordered again.
    Closed when a part was: what the customer has stays delivered."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    reason = reason.strip()
    if not order.is_waiting:
        raise OrderRefused(f"This order is already {order.get_status_display().lower()}.")
    if not reason:
        raise OrderRefused("Say why the order is being stopped.")
    order.status = Order.Status.CLOSED if order.status == Order.Status.PARTLY_DELIVERED else Order.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.cancelled_by = cancelled_by
    order.cancel_reason = reason[:200]
    order.save()
    return order


@transaction.atomic
def deliver(order, quantities, *, delivered_by):
    """Goods leave for the customer: {line id: quantity}. Products whose stock is counted leave stock too."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not order.is_waiting:
        raise OrderRefused(f"This order is {order.get_status_display().lower()}, so nothing can be delivered on it.")
    lines = {line.pk: line for line in order.lines.all()}
    leaving = [(lines.get(pk), quantity) for pk, quantity in quantities.items() if quantity]
    if not leaving:
        raise OrderRefused("Fill in what is delivered.")
    delivery = Delivery.objects.create(order=order, delivered_by=delivered_by)
    for line, quantity in leaving:
        if line is None:
            raise OrderRefused("That line is not on this order.")
        if quantity < 0:
            raise OrderRefused("A quantity can't be less than zero.")
        if quantity > line.outstanding:
            raise OrderRefused(f"{line.description}: only {plain(line.outstanding)} still to deliver.")
        movement = None
        item = StockItem.objects.filter(product=line.product_id).first() if line.product_id and modules.is_on("stock") else None
        if item:
            try:
                movement = move_stock(item, kind=StockMovement.Kind.OUT, quantity=quantity, recorded_by=delivered_by,
                                      reference=delivery.number, document=order.number)
            except StockRefused as refused:
                raise OrderRefused(f"{line.description}: {refused}")
        DeliveryLine.objects.create(delivery=delivery, line=line, quantity=quantity, movement=movement)
    _set_delivery_status(order)
    if order.owner != delivered_by:
        notify(order.owner, f"{order.number} for {order.quote.customer.name[:100]} is now {order.get_status_display().lower()}.",
               reverse("sales:order_detail", args=[order.pk]))
    return delivery


@transaction.atomic
def undo_delivery(delivery, *, undone_by, reason):
    """This delivery was booked by mistake: the goods are back in stock and still to be delivered. All or nothing."""
    order = Order.objects.select_for_update().get(pk=delivery.order_id)
    delivery = Delivery.objects.get(pk=delivery.pk)
    reason = reason.strip()
    if not reason:
        raise OrderRefused("Say why the delivery is being undone.")
    if delivery.undone_at:
        raise OrderRefused("This delivery has already been undone.")
    if order.status == Order.Status.CLOSED:
        raise OrderRefused("This order is closed, so its deliveries can't change.")
    for line in delivery.lines.select_related("movement", "line"):
        if line.movement:
            try:
                reverse_movement(line.movement, recorded_by=undone_by, reason=reason, document=order.number)
            except StockRefused as refused:
                raise OrderRefused(f"{line.line.description}: {refused}")
    delivery.undone_at = timezone.now()
    delivery.undone_by = undone_by
    delivery.undo_reason = reason[:200]
    delivery.save()
    _set_delivery_status(order)
    return delivery


def _set_delivery_status(order):
    lines = list(order.lines.prefetch_related("delivery_lines__delivery"))
    if all(line.outstanding <= 0 for line in lines):
        order.status = Order.Status.DELIVERED
    elif any(line.delivered for line in lines):
        order.status = Order.Status.PARTLY_DELIVERED
    else:
        order.status = Order.Status.OPEN
    order.save()
