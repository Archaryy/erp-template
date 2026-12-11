from django import forms
from django.contrib.auth.models import User
from django.db.models import Q

from .models import Contact, Customer, Product
from .rules import visible_customers


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "industry", "email", "phone", "website", "address", "status", "owner"]

    def __init__(self, *args, can_assign_owner=False, **kwargs):
        super().__init__(*args, **kwargs)
        if can_assign_owner:
            # Offer people who can work with customers, via a role or a direct key
            # (plus the current owner, if any).
            candidates = User.objects.filter(is_active=True).filter(
                Q(is_superuser=True)
                | Q(groups__permissions__codename="view_customer")
                | Q(user_permissions__codename="view_customer")
                | Q(pk=self.instance.owner_id)
            )
            self.fields["owner"].queryset = candidates.distinct().order_by("username")
            self.fields["owner"].empty_label = "(nobody)"
        else:
            # Reps can't hand customers around: the view sets/keeps the owner.
            del self.fields["owner"]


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