"""Importing customers from a CSV file. Every imported customer belongs to the person importing."""
from apps.core.csv_tools import Importer, choice

from .forms import CustomerForm
from .models import Customer


class CustomerImport(Importer):
    key = "customers"
    title = "Import customers"
    permission = "sales.add_customer"
    required = ["name"]
    optional = ["industry", "email", "phone", "website", "address", "status"]
    ignored = ["owner"]  # in the export, but an import always gives the customers to you
    back_url_name = "sales:customer_list"

    def form(self, row, user):
        data = {field: row.get(field, "") for field in self.required + self.optional}
        data["status"] = choice(data["status"], Customer.Status.choices, Customer.Status.PROSPECT)
        return CustomerForm(data=data)

    def save(self, form, user):
        customer = form.save(commit=False)
        customer.owner = user
        customer.save()
        return customer

    def preview_columns(self):
        return ["name", "email", "status"]
