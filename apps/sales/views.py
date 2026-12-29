from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    DeliverForm, OrderDateForm, PaymentForm,
    ContactForm, CustomerForm, LeadConvertForm, LeadForm, OpportunityForm, ProductForm,
    QuoteForm, QuoteLineFormSet,
)
from .models import Contact, Customer, Delivery, Invoice, Lead, Opportunity, Order, Payment, Product, Quote
from .rules import (
    QUOTE_ACTIONS, STAGE_MOVES, allowed_quote_targets, allowed_targets,
    visible_customers, visible_leads, visible_opportunities, visible_invoices, visible_orders, visible_quotes,
)
from .services import (
    InvoiceRefused, LeadNotConvertible, OrderRefused, PaymentRefused, cancel_order, convert_lead,
    create_invoice, create_order, deliver, record_payment, reverse_payment, set_expected_date, undo_delivery,
    void_invoice,
)
from apps.core import csv_tools
from apps.core.pagination import keep_filters, paginate
from apps.core.params import whole_number

def can_assign_owner(user):
    return user.has_perm("sales.view_all_customer")

@login_required
@permission_required("sales.view_customer", raise_exception=True)
def customer_list(request):
    customers = visible_customers(request.user).select_related("owner")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        customers = customers.filter(
            Q(name__icontains=q) | Q(email__icontains=q) | Q(industry__icontains=q)
        )
    if status in Customer.Status.values:
        customers = customers.filter(status=status)
    if request.GET.get("export") == "csv":  # same rows as the screen: your own customers, with the filters
        return csv_tools.export("customers", [
            ("name", lambda c: c.name), ("industry", lambda c: c.industry), ("email", lambda c: c.email),
            ("phone", lambda c: c.phone), ("website", lambda c: c.website), ("address", lambda c: c.address),
            ("status", lambda c: c.status), ("owner", lambda c: c.owner.username if c.owner else ""),
        ], customers)
    page = paginate(request, customers)
    return render(request, "sales/customer_list.html", {
        "customers": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": Customer.Status.choices,
        "q": q,
        "status": status,
    })


@login_required
@permission_required("sales.view_customer", raise_exception=True)
def customer_detail(request, pk):
    # 404 (not 403) for someone else's customer: don't even confirm it exists.
    customer = get_object_or_404(visible_customers(request.user).select_related("owner"), pk=pk)
    return render(request, "sales/customer_detail.html", {
        "customer": customer,
        "contacts": customer.contacts.all(),
    })


@login_required
@permission_required("sales.add_customer", raise_exception=True)
def customer_create(request):
    assign = can_assign_owner(request.user)
    form = CustomerForm(
        request.POST or None,
        can_assign_owner=assign,
        initial={"owner": request.user.pk},
    )
    if request.method == "POST" and form.is_valid():
        customer = form.save(commit=False)
        if not assign or customer.owner is None:
            customer.owner = request.user
        customer.save()
        messages.success(request, "Customer created.")
        return redirect("sales:customer_detail", pk=customer.pk)
    return render(request, "sales/form.html", {
        "form": form,
        "title": "Add customer",
        "cancel_url": reverse("sales:customer_list"),
    })


@login_required
@permission_required("sales.change_customer", raise_exception=True)
def customer_edit(request, pk):
    customer = get_object_or_404(visible_customers(request.user), pk=pk)
    form = CustomerForm(
        request.POST or None, instance=customer,
        can_assign_owner=can_assign_owner(request.user),
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Customer updated.")
        return redirect("sales:customer_detail", pk=customer.pk)
    return render(request, "sales/form.html", {
        "form": form,
        "title": f"Edit {customer.name}",
        "cancel_url": reverse("sales:customer_detail", args=[customer.pk]),
    })


@login_required
@permission_required("sales.add_contact", raise_exception=True)
def contact_create(request):
    initial = {}
    cancel_url = reverse("sales:customer_list")
    customer_id = request.GET.get("customer", "")
    if whole_number(customer_id) and visible_customers(request.user).filter(pk=customer_id).exists():
        initial["customer"] = customer_id
        cancel_url = reverse("sales:customer_detail", args=[customer_id])
    form = ContactForm(request.POST or None, initial=initial, user=request.user)
    if request.method == "POST" and form.is_valid():
        contact = form.save()
        messages.success(request, "Contact added.")
        return redirect("sales:customer_detail", pk=contact.customer_id)
    return render(request, "sales/form.html", {
        "form": form, "title": "Add contact", "cancel_url": cancel_url,
    })


@login_required
@permission_required("sales.change_contact", raise_exception=True)
def contact_edit(request, pk):
    contact = get_object_or_404(
        Contact.objects.filter(customer__in=visible_customers(request.user)), pk=pk
    )
    form = ContactForm(request.POST or None, instance=contact, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Contact updated.")
        return redirect("sales:customer_detail", pk=contact.customer_id)
    return render(request, "sales/form.html", {
        "form": form,
        "title": f"Edit {contact.full_name}",
        "cancel_url": reverse("sales:customer_detail", args=[contact.customer_id]),
    })
@login_required
@permission_required("sales.view_product", raise_exception=True)
def product_list(request):
    products = Product.objects.all()
    # Row rule: people who can't edit the price list only see products on sale.
    if not request.user.has_perm("sales.change_product"):
        products = products.filter(is_active=True)
    q = request.GET.get("q", "").strip()
    if q:
        products = products.filter(
            Q(name__icontains=q) | Q(sku__icontains=q) | Q(category__icontains=q)
        )
    page = paginate(request, products)
    return render(request, "sales/product_list.html", {
        "products": page, "page": page, "filters": keep_filters(request), "q": q,
    })


@login_required
@permission_required("sales.add_product", raise_exception=True)
def product_create(request):
    form = ProductForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Product created.")
        return redirect("sales:product_list")
    return render(request, "sales/form.html", {
        "form": form,
        "title": "Add product",
        "cancel_url": reverse("sales:product_list"),
    })


@login_required
@permission_required("sales.change_product", raise_exception=True)
def product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = ProductForm(request.POST or None, instance=product)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Product updated.")
        return redirect("sales:product_list")
    return render(request, "sales/form.html", {
        "form": form,
        "title": f"Edit {product.name}",
        "cancel_url": reverse("sales:product_list"),
    })

# ---------- Leads ----------

def save_owned(form, user, may_assign):
    """Save a new record; the creator becomes the owner unless a manager picked someone."""
    record = form.save(commit=False)
    if not may_assign or record.owner is None:
        record.owner = user
    record.save()
    return record


@login_required
@permission_required("sales.view_lead", raise_exception=True)
def lead_list(request):
    leads = visible_leads(request.user).select_related("owner", "campaign")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        leads = leads.filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q)
            | Q(company__icontains=q) | Q(email__icontains=q)
        )
    if status in Lead.Status.values:
        leads = leads.filter(status=status)
    if request.GET.get("export") == "csv":
        return csv_tools.export("leads", [
            ("first_name", lambda l: l.first_name), ("last_name", lambda l: l.last_name), ("company", lambda l: l.company),
            ("email", lambda l: l.email), ("phone", lambda l: l.phone), ("source", lambda l: l.get_source_display()),
            ("status", lambda l: l.get_status_display()), ("campaign", lambda l: l.campaign.name if l.campaign else ""),
            ("owner", lambda l: l.owner.username if l.owner else ""), ("created", lambda l: timezone.localdate(l.created_at).isoformat()),
        ], leads)
    page = paginate(request, leads)
    return render(request, "sales/lead_list.html", {
        "leads": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": Lead.Status.choices,
        "q": q,
        "status": status,
    })


@login_required
@permission_required("sales.add_lead", raise_exception=True)
def lead_create(request):
    assign = request.user.has_perm("sales.view_all_lead")
    form = LeadForm(request.POST or None, can_assign_owner=assign,
                    initial={"owner": request.user.pk})
    if request.method == "POST" and form.is_valid():
        save_owned(form, request.user, assign)
        messages.success(request, "Lead created.")
        return redirect("sales:lead_list")
    return render(request, "sales/form.html", {
        "form": form, "title": "Add lead", "cancel_url": reverse("sales:lead_list"),
    })


@login_required
@permission_required("sales.change_lead", raise_exception=True)
@transaction.atomic
def lead_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    lead = get_object_or_404(visible_leads(request.user).select_for_update(), pk=pk)
    if lead.status == Lead.Status.CONVERTED:
        messages.error(request, "This lead was already converted. Edit the opportunity instead.")
        return redirect("sales:lead_list")
    form = LeadForm(request.POST or None, instance=lead,
                    can_assign_owner=request.user.has_perm("sales.view_all_lead"))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Lead updated.")
        return redirect("sales:lead_list")
    return render(request, "sales/form.html", {
        "form": form, "title": f"Edit {lead.full_name}", "cancel_url": reverse("sales:lead_list"),
    })


@login_required
@permission_required(
    ["sales.change_lead", "sales.add_customer", "sales.add_contact", "sales.add_opportunity"],
    raise_exception=True,
)
def lead_convert(request, pk):
    lead = get_object_or_404(visible_leads(request.user), pk=pk)
    if lead.status in (Lead.Status.CONVERTED, Lead.Status.LOST):
        messages.error(request, f"This lead is already {lead.get_status_display().lower()}.")
        return redirect("sales:lead_list")
    form = LeadConvertForm(request.POST or None, user=request.user, lead=lead)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            convert_lead(
                lead,
                fallback_owner=request.user,
                customer=data["customer"],
                new_customer_name=data["new_customer_name"],
                title=data["title"],
                expected_value=data["expected_value"],
                expected_close_date=data["expected_close_date"],
            )
        except LeadNotConvertible as error:
            messages.error(request, str(error))
            return redirect("sales:lead_list")
        messages.success(request, f"{lead.full_name} converted. The deal is on the pipeline board.")
        return redirect("sales:opportunity_board")
    return render(request, "sales/form.html", {
        "form": form,
        "title": f"Convert {lead.full_name} to an opportunity",
        "cancel_url": reverse("sales:lead_list"),
    })


# ---------- Opportunities (the pipeline board) ----------

def board_context(request, notice=None, level="success"):
    opportunities = visible_opportunities(request.user).select_related("customer", "owner")
    columns = []
    for value, label in Opportunity.Stage.choices:
        cards = [o for o in opportunities if o.stage == value]
        for card in cards:
            card.moves = STAGE_MOVES[card.stage]
        columns.append({
            "label": label,
            "cards": cards,
            "total": sum((o.expected_value for o in cards), Decimal("0")),
        })
    return {
        "columns": columns,
        "can_move": request.user.has_perm("sales.change_opportunity"),
        "notice": notice,
        "notice_level": level,
    }


@login_required
@permission_required("sales.view_opportunity", raise_exception=True)
def opportunity_board(request):
    return render(request, "sales/opportunity_board.html", board_context(request))


@login_required
@permission_required("sales.add_opportunity", raise_exception=True)
def opportunity_create(request):
    assign = request.user.has_perm("sales.view_all_opportunity")
    form = OpportunityForm(request.POST or None, user=request.user, can_assign_owner=assign,
                           initial={"owner": request.user.pk})
    if request.method == "POST" and form.is_valid():
        save_owned(form, request.user, assign)
        messages.success(request, "Opportunity created.")
        return redirect("sales:opportunity_board")
    return render(request, "sales/form.html", {
        "form": form, "title": "Add opportunity", "cancel_url": reverse("sales:opportunity_board"),
    })


@login_required
@permission_required("sales.change_opportunity", raise_exception=True)
@transaction.atomic
def opportunity_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    opportunity = get_object_or_404(visible_opportunities(request.user).select_for_update(), pk=pk)
    form = OpportunityForm(request.POST or None, instance=opportunity, user=request.user,
                           can_assign_owner=request.user.has_perm("sales.view_all_opportunity"))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Opportunity updated.")
        return redirect("sales:opportunity_board")
    return render(request, "sales/form.html", {
        "form": form, "title": f"Edit {opportunity.title}",
        "cancel_url": reverse("sales:opportunity_board"),
    })


@login_required
@permission_required("sales.change_opportunity", raise_exception=True)
@require_POST
def opportunity_move(request, pk):
    visible = get_object_or_404(visible_opportunities(request.user), pk=pk)
    target = request.POST.get("to", "")
    seen_stage = request.POST.get("from", "")  # the stage this person was looking at
    level = "success"
    with transaction.atomic():
        opportunity = Opportunity.objects.select_for_update().get(pk=visible.pk)
        if opportunity.stage != seen_stage:
            # Someone else moved it after this person loaded the board.
            notice = (f'"{opportunity.title}" was already moved to '
                      f'{opportunity.get_stage_display()} by someone else. Board refreshed.')
            level = "error"
        elif target not in allowed_targets(opportunity.stage):
            notice = "That move isn't allowed."
            level = "error"
        else:
            opportunity.stage = target
            opportunity.save()
            notice = f'"{opportunity.title}" moved to {opportunity.get_stage_display()}.'
    if request.headers.get("HX-Request"):
        # HTMX asked: send back just the refreshed board.
        return render(request, "sales/_board.html", board_context(request, notice, level))
    (messages.error if level == "error" else messages.success)(request, notice)
    return redirect("sales:opportunity_board")

# ---------- Quotes ----------

@login_required
@permission_required("sales.view_quote", raise_exception=True)
def quote_list(request):
    quotes = visible_quotes(request.user).select_related("customer", "owner").prefetch_related("lines")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        quotes = quotes.filter(Q(number__icontains=q) | Q(customer__name__icontains=q))
    if status in Quote.Status.values:
        quotes = quotes.filter(status=status)
    page = paginate(request, quotes)
    return render(request, "sales/quote_list.html", {
        "quotes": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": Quote.Status.choices,
        "q": q,
        "status": status,
    })


@login_required
@permission_required("sales.view_quote", raise_exception=True)
def quote_detail(request, pk):
    quote = get_object_or_404(
        visible_quotes(request.user).select_related("customer", "owner", "opportunity"), pk=pk
    )
    can_change = request.user.has_perm("sales.change_quote")
    invoices = []
    if request.user.has_perm("sales.view_invoice"):
        invoices = visible_invoices(request.user).filter(quote=quote)
    orders = []
    if request.user.has_perm("sales.view_order"):
        orders = visible_orders(request.user).filter(quote=quote)
    return render(request, "sales/quote_detail.html", {
        "orders": orders,
        "can_order": (
            quote.status == Quote.Status.ACCEPTED
            and request.user.has_perm("sales.add_order")
            and not quote.orders.exclude(status=Order.Status.CANCELLED).exists()
        ),
        "invoices": invoices,
        "can_invoice": (
            quote.status == Quote.Status.ACCEPTED
            and request.user.has_perm("sales.add_invoice")
            and not quote.invoices.exclude(status=Invoice.Status.VOID).exists()
        ),
        "quote": quote,
        "lines": quote.lines.select_related("product"),
        "actions": QUOTE_ACTIONS[quote.status] if can_change else [],
    })


@login_required
@permission_required("sales.add_quote", raise_exception=True)
def quote_create(request):
    assign = request.user.has_perm("sales.view_all_quote")
    initial = {"owner": request.user.pk}
    customer_id = request.GET.get("customer", "")
    if whole_number(customer_id) and visible_customers(request.user).filter(pk=customer_id).exists():
        initial["customer"] = customer_id
    form = QuoteForm(request.POST or None, user=request.user, can_assign_owner=assign, initial=initial)
    formset = QuoteLineFormSet(request.POST or None, instance=Quote())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            quote = save_owned(form, request.user, assign)
            formset.instance = quote
            formset.save()
        messages.success(request, f"Quote {quote.number} created.")
        return redirect("sales:quote_detail", pk=quote.pk)
    return render(request, "sales/quote_form.html", {
        "form": form, "formset": formset, "title": "New quote",
        "cancel_url": reverse("sales:quote_list"),
    })


@login_required
@permission_required("sales.change_quote", raise_exception=True)
@transaction.atomic
def quote_edit(request, pk):
    # Locked while saving, so nobody can send or accept the quote while its lines are changing.
    quote = get_object_or_404(visible_quotes(request.user).select_for_update(), pk=pk)
    if not quote.is_editable:
        messages.error(request, "Only draft quotes can be edited. Recall it to draft first.")
        return redirect("sales:quote_detail", pk=quote.pk)
    form = QuoteForm(request.POST or None, instance=quote, user=request.user,
                     can_assign_owner=request.user.has_perm("sales.view_all_quote"))
    formset = QuoteLineFormSet(request.POST or None, instance=quote)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        form.save()
        formset.save()
        messages.success(request, "Quote saved.")
        return redirect("sales:quote_detail", pk=quote.pk)
    return render(request, "sales/quote_form.html", {
        "form": form, "formset": formset, "title": f"Edit {quote.number}",
        "cancel_url": reverse("sales:quote_detail", args=[quote.pk]),
    })


@login_required
@permission_required("sales.change_quote", raise_exception=True)
@require_POST
def quote_status(request, pk):
    visible = get_object_or_404(visible_quotes(request.user), pk=pk)
    target = request.POST.get("to", "")
    seen_status = request.POST.get("from", "")
    level = messages.SUCCESS
    with transaction.atomic():
        quote = Quote.objects.select_for_update().get(pk=visible.pk)
        if quote.status != seen_status:
            text = f"{quote.number} is already {quote.get_status_display().lower()} (changed by someone else)."
            level = messages.ERROR
        elif target not in allowed_quote_targets(quote.status):
            text = "That change isn't allowed."
            level = messages.ERROR
        elif target == Quote.Status.SENT and not quote.lines.exists():
            text = "Add at least one line before sending the quote."
            level = messages.ERROR
        else:
            quote.status = target
            quote.save()
            text = f"{quote.number} is now {quote.get_status_display().lower()}."
            if target == Quote.Status.ACCEPTED:
                text += win_linked_deal(request.user, quote)
    messages.add_message(request, level, text)
    return redirect("sales:quote_detail", pk=quote.pk)
def win_linked_deal(user, quote):
    """An accepted quote closes its deal, but only where that is allowed (see the rules above)."""
    if not quote.opportunity_id or not user.has_perm("sales.change_opportunity"):
        return ""
    deal = (
        visible_opportunities(user)
        .select_for_update()
        .filter(
            pk=quote.opportunity_id,
            stage__in=[Opportunity.Stage.PROPOSAL, Opportunity.Stage.NEGOTIATION],
        )
        .first()
    )
    if deal is None:
        return ""
    deal.stage = Opportunity.Stage.WON
    deal.save()
    return f' The deal "{deal.title}" moved to Won.'


@login_required
@permission_required("sales.add_invoice", raise_exception=True)
@require_POST
def invoice_create(request, pk):
    quote = get_object_or_404(visible_quotes(request.user), pk=pk)
    try:
        invoice = create_invoice(quote)
    except InvoiceRefused as refused:
        messages.error(request, str(refused))
        return redirect("sales:quote_detail", pk=quote.pk)
    messages.success(request, f"Invoice {invoice.number} created.")
    return redirect("sales:invoice_detail", pk=invoice.pk)


@login_required
@permission_required("sales.view_invoice", raise_exception=True)
def invoice_list(request):
    invoices = visible_invoices(request.user).select_related("customer", "owner").prefetch_related("payments")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        invoices = invoices.filter(Q(number__icontains=q) | Q(customer__name__icontains=q))
    if status in Invoice.Status.values:
        invoices = invoices.filter(status=status)
    elif status == "overdue":
        invoices = invoices.filter(
            status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTLY_PAID], due_date__lt=timezone.localdate(),
        )
    page = paginate(request, invoices)
    return render(request, "sales/invoice_list.html", {
        "invoices": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": [*Invoice.Status.choices, ("overdue", "Overdue")],
        "q": q,
        "status": status,
    })


def render_invoice(request, invoice, payment_form=None):
    """The invoice page. The payment form is offered only while money can still be taken."""
    open_statuses = (Invoice.Status.UNPAID, Invoice.Status.PARTLY_PAID)
    if invoice.status in open_statuses and request.user.has_perm("sales.add_payment"):
        payment_form = payment_form or PaymentForm(initial={"amount": invoice.balance})
    else:
        payment_form = None
    payments = invoice.payments.select_related("reversal")
    orders = Order.objects.none()
    if request.user.has_perm("sales.view_order"):
        orders = visible_orders(request.user).filter(quote=invoice.quote_id).exclude(status=Order.Status.CANCELLED)
    return render(request, "sales/invoice_detail.html", {
        "invoice": invoice,
        "orders": orders,
        "quote": invoice.quote,
        "lines": invoice.lines.all(),
        "payments": payments,
        "payment_form": payment_form,
        "can_reverse": request.user.has_perm("sales.add_payment"),
        "can_void": (
            invoice.status != Invoice.Status.VOID
            and not invoice.amount_paid
            and request.user.has_perm("sales.change_invoice")
        ),
    })


def get_invoice(request, pk):
    return get_object_or_404(
        visible_invoices(request.user).select_related("customer", "quote"), pk=pk
    )


@login_required
@permission_required("sales.view_invoice", raise_exception=True)
def invoice_detail(request, pk):
    return render_invoice(request, get_invoice(request, pk))


@login_required
@permission_required("sales.add_payment", raise_exception=True)
@require_POST
def payment_add(request, pk):
    invoice = get_invoice(request, pk)
    form = PaymentForm(request.POST)
    if form.is_valid():
        try:
            record_payment(invoice, recorded_by=request.user, **form.cleaned_data)
        except PaymentRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, "Payment recorded.")
            return redirect("sales:invoice_detail", pk=invoice.pk)
    invoice = get_invoice(request, pk)  # fresh, in case someone else just paid
    if invoice.status not in (Invoice.Status.UNPAID, Invoice.Status.PARTLY_PAID):
        for error in form.non_field_errors():
            messages.error(request, error)
    return render_invoice(request, invoice, form)


@login_required
@permission_required("sales.change_invoice", raise_exception=True)
@require_POST
def invoice_void(request, pk):
    invoice = get_invoice(request, pk)
    try:
        void_invoice(invoice)
    except InvoiceRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, f"{invoice.number} is now void.")
    return redirect("sales:invoice_detail", pk=invoice.pk)


@login_required
@permission_required("sales.add_payment", raise_exception=True)
@require_POST
def payment_reverse(request, pk):
    payment = get_object_or_404(Payment, pk=pk, invoice__in=visible_invoices(request.user))
    try:
        reverse_payment(payment, recorded_by=request.user, reason=request.POST.get("reason", ""))
    except PaymentRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Payment reversed.")
    return redirect("sales:invoice_detail", pk=payment.invoice_id)


# ---- Orders ----------------------------------------------------------------

@login_required
@permission_required("sales.add_order", raise_exception=True)
@require_POST
def order_create(request, pk):
    quote = get_object_or_404(visible_quotes(request.user), pk=pk)
    try:
        order = create_order(quote)
    except OrderRefused as refused:
        messages.error(request, str(refused))
        return redirect("sales:quote_detail", pk=quote.pk)
    messages.success(request, f"Order {order.number} created.")
    return redirect("sales:order_detail", pk=order.pk)


@login_required
@permission_required("sales.view_order", raise_exception=True)
def order_list(request):
    orders = visible_orders(request.user).select_related("quote__customer", "owner")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        orders = orders.filter(Q(number__icontains=q) | Q(quote__customer__name__icontains=q))
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    elif status in ("to_deliver", "late"):
        orders = orders.filter(status__in=Order.WAITING)
        if status == "late":
            orders = orders.filter(expected_date__lt=timezone.localdate())
    page = paginate(request, orders)
    return render(request, "sales/order_list.html", {
        "orders": page, "page": page, "filters": keep_filters(request),
        "statuses": [*Order.Status.choices, ("to_deliver", "To deliver"), ("late", "Late")], "q": q, "status": status,
    })


def get_order(request, pk):
    return get_object_or_404(
        visible_orders(request.user).select_related("quote__customer", "cancelled_by")
        .prefetch_related("lines__delivery_lines__delivery"), pk=pk
    )


def live_invoices(user, order):
    """What was billed for the same quote and still counts, as far as this person may see invoices."""
    if not user.has_perm("sales.view_invoice"):
        return Invoice.objects.none()
    return visible_invoices(user).filter(quote=order.quote_id).exclude(status=Invoice.Status.VOID)


def render_order(request, order, date_form=None, deliver_form=None):
    can_change = order.is_waiting and request.user.has_perm("sales.change_order")
    return render(request, "sales/order_detail.html", {
        "order": order,
        "quote": order.quote,  # accepted, so its tax and totals can no longer change
        "lines": order.lines.all(),
        "invoices": live_invoices(request.user, order),
        "can_change": can_change,
        "date_form": (date_form or OrderDateForm(instance=order)) if can_change else None,
        "show_prices": request.user.has_perm("sales.view_quote"),  # the warehouse delivers, but needs no prices
        "deliveries": order.deliveries.select_related("delivered_by", "undone_by").prefetch_related("lines__line"),
        "deliver_form": (deliver_form or DeliverForm(order=order))
        if order.is_waiting and request.user.has_perm("sales.add_delivery") else None,
        "can_undo": order.status != Order.Status.CLOSED and request.user.has_perm("sales.undo_delivery"),
    })


@login_required
@permission_required("sales.view_order", raise_exception=True)
def order_detail(request, pk):
    return render_order(request, get_order(request, pk))


@login_required
@permission_required("sales.change_order", raise_exception=True)
@require_POST
def order_date(request, pk):
    order = get_order(request, pk)
    form = OrderDateForm(request.POST, instance=order)
    if not form.is_valid() and order.is_waiting:
        return render_order(request, get_order(request, pk), form)
    try:
        set_expected_date(order, form.cleaned_data.get("expected_date"))
    except OrderRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Expected delivery saved.")
    return redirect("sales:order_detail", pk=pk)


@login_required
@permission_required("sales.change_order", raise_exception=True)
@require_POST
def order_cancel(request, pk):
    order = get_order(request, pk)
    try:
        order = cancel_order(order, cancelled_by=request.user, reason=request.POST.get("reason", ""))
    except OrderRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, f"{order.number} is now {order.get_status_display().lower()}.")
        for invoice in live_invoices(request.user, order):
            messages.error(request, f"Invoice {invoice.number} was not cancelled with it. If the customer should not pay, have it voided too.")
    return redirect("sales:order_detail", pk=pk)


# ---- Deliveries ------------------------------------------------------------

@login_required
@permission_required("sales.add_delivery", raise_exception=True)
@require_POST
def order_deliver(request, pk):
    order = get_order(request, pk)
    form = DeliverForm(request.POST, order=order)
    if form.is_valid():
        try:
            delivery = deliver(order, form.quantities(), delivered_by=request.user)
        except OrderRefused as refused:
            if not order.is_waiting:  # the form is gone, so say it at the top
                messages.error(request, str(refused))
            form.add_error(None, str(refused))
        else:
            messages.success(request, f"Delivered. Delivery note {delivery.number} is ready to print.")
            return redirect("sales:order_detail", pk=order.pk)
    return render_order(request, order, deliver_form=form)


def get_delivery(request, pk):
    return get_object_or_404(
        Delivery.objects.filter(order__in=visible_orders(request.user)).select_related("order__quote__customer"), pk=pk
    )


@login_required
@permission_required("sales.view_order", raise_exception=True)
def delivery_detail(request, pk):
    delivery = get_delivery(request, pk)
    return render(request, "sales/delivery_detail.html", {
        "delivery": delivery, "order": delivery.order, "lines": delivery.lines.select_related("line__product"),
    })


@login_required
@permission_required("sales.undo_delivery", raise_exception=True)
@require_POST
def delivery_undo(request, pk):
    delivery = get_delivery(request, pk)
    try:
        undo_delivery(delivery, undone_by=request.user, reason=request.POST.get("reason", ""))
    except OrderRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Delivery undone. These goods are still to be delivered.")
    return redirect("sales:order_detail", pk=delivery.order_id)
