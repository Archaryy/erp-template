from decimal import Decimal

from django import forms

from apps.sales.models import Product

from .models import StockItem, StockMovement


class StockItemForm(forms.ModelForm):
    opening = forms.DecimalField(
        label="In stock now", max_digits=10, decimal_places=2, min_value=0, required=False,
        help_text="Leave empty if there is none yet.",
    )

    class Meta:
        model = StockItem
        fields = ["product", "minimum"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(is_active=True, stock_item__isnull=True)
        self.fields["product"].help_text = "Only products on sale that are not counted yet."


class MinimumForm(forms.ModelForm):
    class Meta:
        model = StockItem
        fields = ["minimum"]


class MoveForm(forms.Form):
    kind = forms.ChoiceField(label="What happened", choices=[
        (StockMovement.Kind.IN.value, "Stock in"), (StockMovement.Kind.OUT.value, "Stock out"),
    ])
    quantity = forms.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    reference = forms.CharField(label="Note, e.g. a delivery number (optional)", max_length=100, required=False)


class CountForm(forms.Form):
    prefix = "count"
    counted = forms.DecimalField(label="Counted", max_digits=10, decimal_places=2, min_value=0)
    reason = forms.CharField(max_length=200)
