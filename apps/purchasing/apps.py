from django.apps import AppConfig


class PurchasingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.purchasing"
    verbose_name = "Purchasing"

    def ready(self):
        from apps.core import audit

        audit.register(
            self.get_model("Supplier"),
            self.get_model("PurchaseOrder"),
            self.get_model("PurchaseLine"),
            self.get_model("Receipt"),
            self.get_model("ReceiptLine"),
        )
