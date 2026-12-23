"""Importing employees from a CSV file. The columns are the same as the employee export."""
from apps.core.csv_tools import Importer, choice, iso_date

from .forms import EmployeeForm
from .models import Department, Employee, Position


class EmployeeImport(Importer):
    key = "employees"
    title = "Import employees"
    permission = "hrd.add_employee"
    required = ["employee_number", "first_name", "last_name", "email", "department", "position", "hire_date"]
    optional = ["phone", "manager", "status"]
    unique = ["employee_number", "email"]
    back_url_name = "hrd:employee_list"

    def form(self, row, user):
        problems = {}
        department = Department.objects.filter(name__iexact=row["department"]).first()
        if department is None:
            problems["department"] = f'No department called "{row["department"]}".'
        position = None
        if department:
            position = Position.objects.filter(department=department, title__iexact=row["position"]).first()
            if position is None:
                problems["position"] = f'No position "{row["position"]}" in {department.name}.'
        manager = None
        if row.get("manager"):
            manager = Employee.objects.filter(employee_number__iexact=row["manager"]).first()
            if manager is None:
                problems["manager"] = f'No employee number "{row["manager"]}". Import managers first, or leave it empty.'
        hired = iso_date(row["hire_date"])
        if hired is None:
            problems["hire_date"] = "Use the form 2026-12-31."
        form = EmployeeForm(data={
            "employee_number": row["employee_number"], "first_name": row["first_name"],
            "last_name": row["last_name"], "email": row["email"], "phone": row.get("phone", ""),
            "department": department.pk if department else "", "position": position.pk if position else "",
            "manager": manager.pk if manager else "", "hire_date": hired.isoformat() if hired else "",
            "status": choice(row.get("status", ""), Employee.Status.choices, Employee.Status.PROBATION),
            "user": "",
        })
        form.is_valid()
        for field, message in problems.items():  # say what was wrong in the file, not "this field is required"
            form.errors.pop(field, None)
            form.add_error(None, f"{field}: {message}")
        return form

    def preview_columns(self):
        return ["employee_number", "first_name", "last_name"]
