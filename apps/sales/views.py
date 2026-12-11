from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .forms import ContactForm, CustomerForm
from .models import Contact, Customer
from .rules import visible_customers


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
    return render(request, "sales/customer_list.html", {
        "customers": customers,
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
    if customer_id.isdigit() and visible_customers(request.user).filter(pk=customer_id).exists():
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
