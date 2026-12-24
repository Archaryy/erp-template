from django.apps import AppConfig


class HrdConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.hrd"
    verbose_name = "HRD"

    def ready(self):
        from django.urls import reverse

        from apps.core import attachments, audit, csv_tools

        from .imports import EmployeeImport

        csv_tools.register_import(EmployeeImport())

        audit.register(
            self.get_model("Department"),
            self.get_model("Position"),
            self.get_model("Employee"),
            self.get_model("LeaveType"),
            self.get_model("LeaveRequest"),
            self.get_model("Attendance"),
            self.get_model("JobOpening"),
            self.get_model("Candidate"),
        )
        # Pay is private, even from people who may read the audit log.
        audit.register(self.get_model("Payslip"), hide={"base_salary", "allowances", "deductions", "note"})
        # Files on people: contracts, IDs, CVs. Only HR roles that may edit the record see them,
        # so Finance and Company Admin (who can view employees) do not.
        attachments.allow(
            self.get_model("Employee"), view="hrd.change_employee", change="hrd.change_employee",
            url=lambda employee: reverse("hrd:employee_detail", args=[employee.pk]),
        )
        attachments.allow(
            self.get_model("Candidate"), view="hrd.view_candidate", change="hrd.change_candidate",
            url=lambda candidate: reverse("hrd:candidate_detail", args=[candidate.pk]),
        )
