from django import forms
from django.contrib.auth.models import User
from django.db.models import Q

from .models import Contact, Customer, Lead, Opportunity, Product
from .rules import visible_customers


def owner_choices(current_owner_id=None):
    """People who can own sales records: anyone who can view customers (plus the current owner)."""
    return (
        User.objects.filter(is_active=True)
        .filter(
            Q(is_superuser=True)
            | Q(groups__permissions__codename="view_customer")
            | Q(user_permissions__codename="view_customer")
            | Q(pk=current_owner_id)
        )
        .distinct()
        .order_by("username")
    )


class OwnedForm(forms.ModelForm):
    """Base for forms with an 'owner' field: only people who may assign owners see it.

    Everyone else never sees the field, and the view sets the owner for them.
    """

    def __init__(self, *args, can_assign_owner=False, **kwargs):
        super().__init__(*args, **kwargs)
        if can_assign_owner:
            self.fields["owner"].queryset = owner_choices(self.instance.owner_id)
            self.fields["owner"].empty_label = "(nobody)"
        else:
            del self.fields["owner"]


class CustomerForm(OwnedForm):
    class Meta:
        model = Customer
        fields = ["name", "industry", "email", "phone", "website", "address", "status", "owner"]


class ContactForm(forms.ModelForm):
    class Meta:
        model = Contact
        fields = ["customer", "first_name", "last_name", "job_title", "email", "phone", "is_primary"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        # Only customers this user is allowed to see can be chosen.
        self.fields["customer"].queryset = visible_customers(user)

    def save(self, commit=True):
        contact = super().save(commit=commit)
        if commit and contact.is_primary:
            # One primary contact per customer: demote the others.
            others = Contact.objects.filter(customer=contact.customer, is_primary=True)
            for other in others.exclude(pk=contact.pk):
                other.is_primary = False
                other.save(update_fields=["is_primary"])
        return contact


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["sku", "name", "category", "description", "unit", "unit_price", "is_active"]


class LeadForm(OwnedForm):
    class Meta:
        model = Lead
        fields = [
            "first_name", "last_name", "company", "email", "phone",
            "source", "status", "notes", "owner",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # "Converted" is set only by the Convert action, never by hand.
        self.fields["status"].choices = [
            choice for choice in Lead.Status.choices if choice[0] != Lead.Status.CONVERTED
        ]


class OpportunityForm(OwnedForm):
    """The stage is NOT here: it changes only through the board's guarded moves."""

    class Meta:
        model = Opportunity
        fields = ["title", "customer", "expected_value", "expected_close_date", "notes", "owner"]
        widgets = {
            "expected_close_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = visible_customers(user)


class LeadConvertForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.none(), required=False,
        empty_label="(create a new customer)", label="Existing customer",
    )
    new_customer_name = forms.CharField(max_length=200, required=False, label="...or new customer name")
    title = forms.CharField(max_length=200, label="Opportunity title")
    expected_value = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, initial=0)
    expected_close_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def __init__(self, *args, user, lead, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = visible_customers(user)
        if not self.is_bound:
            self.fields["new_customer_name"].initial = lead.company
            self.fields["title"].initial = f"{lead.company or lead.full_name} - new deal"

    def clean(self):
        cleaned = super().clean()
        has_existing = bool(cleaned.get("customer"))
        has_new = bool((cleaned.get("new_customer_name") or "").strip())
        if has_existing and has_new:
            self.add_error("new_customer_name", "Pick an existing customer OR type a new name, not both.")
        elif not has_existing and not has_new:
            self.add_error("new_customer_name", "Pick an existing customer or type a name for a new one.")
        return cleaned