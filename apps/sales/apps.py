from django.apps import AppConfig
class SalesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sales"
    verbose_name = "Sales"

    def ready(self):
        from apps.core import audit, csv_tools

        from .imports import CustomerImport

        csv_tools.register_import(CustomerImport())

        audit.register(
            self.get_model("Customer"),
            self.get_model("Contact"),
            self.get_model("Product"),
            self.get_model("Lead"),
            self.get_model("Opportunity"),
            self.get_model("Quote"),
            self.get_model("QuoteLine"),
            self.get_model("Order"),
            self.get_model("OrderLine"),
            self.get_model("Delivery"),
            self.get_model("DeliveryLine"),
            self.get_model("Invoice"),
            self.get_model("InvoiceLine"),
            self.get_model("Payment"),
        )
