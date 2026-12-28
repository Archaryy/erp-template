from django.apps import AppConfig


class AccountingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounting"
    verbose_name = "Accounting"

    def ready(self):
        from django.urls import reverse

        from apps.core import attachments, audit

        audit.register(self.get_model("ExpenseCategory"), self.get_model("Expense"), self.get_model("ExpensePayment"))
        # The bill or receipt itself.
        attachments.allow(
            self.get_model("Expense"), view="accounting.view_expense", change="accounting.add_expense",
            url=lambda expense: reverse("accounting:expense_detail", args=[expense.pk]),
        )
