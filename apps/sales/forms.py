from django import forms
from django.contrib.auth.models import User
from django.db.models import Q
from django.utils import timezone
from django.forms import inlineformset_factory

from .models import Contact, Customer, Lead, Opportunity, Order, Payment, Product, Quote, QuoteLine
from .rules import visible_customers, visible_opportunities
from apps.core import modules
from apps.marketing.models import Campaign
from apps.stock.levels import plain, with_levels
from apps.stock.models import StockItem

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
            "source", "campaign", "status", "notes", "owner",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if modules.is_on("marketing"):
            # Finished campaigns aren't offered for new leads (the current one stays).
            self.fields["campaign"].queryset = Campaign.objects.filter(
                ~Q(status=Campaign.Status.COMPLETED) | Q(pk=self.instance.campaign_id))
        else:
            del self.fields["campaign"]  # no Marketing, no campaigns to pick (a stored one is kept)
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

class QuoteForm(OwnedForm):
    """Quote header. The status is NOT here: it changes only through the status buttons."""

    class Meta:
        model = Quote
        fields = ["customer", "opportunity", "issue_date", "valid_until", "tax_rate", "notes", "owner"]
        widgets = {
            "issue_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "valid_until": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = visible_customers(user)
        self.fields["opportunity"].queryset = visible_opportunities(user).select_related("customer")
        self.fields["opportunity"].label_from_instance = lambda o: f"{o.title} ({o.customer.name})"

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        opportunity = cleaned.get("opportunity")
        if customer and opportunity and opportunity.customer_id != customer.pk:
            self.add_error("opportunity", "This opportunity belongs to a different customer.")
        return cleaned


class QuoteLineForm(forms.ModelForm):
    """One row of the quote. Pick a product and its name and price are filled in for you."""

    class Meta:
        model = QuoteLine
        fields = ["product", "description", "quantity", "unit_price"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.product_id)
        )
        # Filled from the product when left empty, so not required on their own.
        self.fields["description"].required = False
        self.fields["unit_price"].required = False

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        if product:
            if not cleaned.get("description"):
                cleaned["description"] = product.name
            if cleaned.get("unit_price") is None:
                cleaned["unit_price"] = product.unit_price  # the price SNAPSHOT
        if not cleaned.get("description"):
            self.add_error("description", "Pick a product or describe the line.")
        if cleaned.get("unit_price") is None and "unit_price" not in self.errors:
            self.add_error("unit_price", "Enter a price (or pick a product).")
        return cleaned


QuoteLineFormSet = inlineformset_factory(
    Quote, QuoteLine, form=QuoteLineForm, extra=3, can_delete=True
)


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["amount", "paid_on", "method", "reference"]
        widgets = {"paid_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
        labels = {"paid_on": "Date received", "reference": "Bank reference (optional)"}

    def clean_paid_on(self):
        paid_on = self.cleaned_data["paid_on"]
        if paid_on > timezone.localdate():
            raise forms.ValidationError("This date is in the future.")
        return paid_on


class OrderDateForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["expected_date"]
        widgets = {"expected_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_expected_date(self):
        expected = self.cleaned_data["expected_date"]
        if expected and expected < self.instance.order_date:
            raise forms.ValidationError("This is before the order date.")
        return expected


class LineQuantitiesForm(forms.Form):
    """How much of each line? One box per line with something outstanding, already filled with that amount.
    Used for deliveries to customers and for goods received from suppliers."""

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.lines = [line for line in order.lines.all() if line.outstanding > 0]
        for line in self.lines:
            self.fields[f"line_{line.pk}"] = forms.DecimalField(
                label=line.description, max_digits=10, decimal_places=2, min_value=0, required=False,
                initial=plain(line.outstanding),
            )

    def quantities(self):
        return {line.pk: self.cleaned_data[f"line_{line.pk}"] for line in self.lines if self.cleaned_data[f"line_{line.pk}"]}


class DeliverForm(LineQuantitiesForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if modules.is_on("stock"):  # say how much there is, before someone promises too much
            items = with_levels(StockItem.objects.filter(product__in=[line.product_id for line in self.lines if line.product_id]))
            levels = {item.product_id: item.level for item in items}
            for line in self.lines:
                if line.product_id in levels:
                    self.fields[f"line_{line.pk}"].help_text = f"{plain(levels[line.product_id])} in stock"
