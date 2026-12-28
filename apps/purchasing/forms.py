from django import forms
from django.db.models import Q
from django.forms import inlineformset_factory

from apps.sales.forms import LineQuantitiesForm
from apps.sales.models import Product

from .models import PurchaseLine, PurchaseOrder, Supplier


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_name", "email", "phone", "address", "is_active"]


class PurchaseOrderForm(forms.ModelForm):
    """The top of the order. The status is NOT here: it changes only through the buttons."""

    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "expected_date", "tax_rate", "notes"]
        widgets = {
            "expected_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(Q(is_active=True) | Q(pk=self.instance.supplier_id))


class PurchaseLineForm(forms.ModelForm):
    """Picking a product fills in its name, never its price: the price list says what we sell for, not what we pay."""

    class Meta:
        model = PurchaseLine
        fields = ["product", "description", "quantity", "unit_price"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(Q(is_active=True) | Q(pk=self.instance.product_id))
        self.fields["description"].required = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("product") and not cleaned.get("description"):
            cleaned["description"] = cleaned["product"].name
        if not cleaned.get("description"):
            self.add_error("description", "Pick a product or describe the line.")
        return cleaned


PurchaseLineFormSet = inlineformset_factory(PurchaseOrder, PurchaseLine, form=PurchaseLineForm, extra=3, can_delete=True)


class ReceiveForm(LineQuantitiesForm):
    reference = forms.CharField(label="Delivery note number (optional)", max_length=100, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reference"] = self.fields.pop("reference")  # below the lines
