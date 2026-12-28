from django.apps import AppConfig


class StockConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.stock"
    verbose_name = "Stock"

    def ready(self):
        from apps.core import audit

        audit.register(self.get_model("StockItem"), self.get_model("StockMovement"))
