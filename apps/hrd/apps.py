from django.apps import AppConfig


class HrdConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.hrd"
    verbose_name = "HRD"

    def ready(self):
        from apps.core import audit

        audit.register(
            self.get_model("Department"),
            self.get_model("Position"),
            self.get_model("Employee"),
            self.get_model("LeaveType"),
            self.get_model("LeaveRequest"),
            self.get_model("Attendance"),
            self.get_model("Payslip"),
            self.get_model("JobOpening"),
            self.get_model("Candidate"),
        )