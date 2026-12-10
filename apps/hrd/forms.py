from django import forms

from .models import (
    Department, Employee, LeaveRequest, LeaveType, Position,
)


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "description", "is_active"]


class PositionForm(forms.ModelForm):
    class Meta:
        model = Position
        fields = ["title", "department", "description", "is_active"]


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            "employee_number", "first_name", "last_name", "email", "phone",
            "department", "position", "manager", "user", "hire_date", "status",
        ]
        widgets = {
            "hire_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def clean(self):
        cleaned = super().clean()
        department = cleaned.get("department")
        position = cleaned.get("position")
        if department and position and position.department_id != department.pk:
            self.add_error("position", "This position belongs to a different department.")
        return cleaned

    def clean_manager(self):
        manager = self.cleaned_data.get("manager")
        if manager and self.instance.pk and manager.pk == self.instance.pk:
            raise forms.ValidationError("An employee cannot be their own manager.")
        return manager


class LeaveTypeForm(forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ["name", "days_per_year", "is_paid", "is_active"]


class LeaveRequestForm(forms.ModelForm):
    """The employee is NOT a field: it is set from the logged-in user."""

    class Meta:
        model = LeaveRequest
        fields = ["leave_type", "start_date", "end_date", "reason"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, employee, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        self.fields["leave_type"].queryset = LeaveType.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end:
            if end < start:
                self.add_error("end_date", "End date cannot be before the start date.")
            else:
                overlapping = LeaveRequest.objects.filter(
                    employee=self.employee,
                    status__in=[LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED],
                    start_date__lte=end,
                    end_date__gte=start,
                )
                if overlapping.exists():
                    raise forms.ValidationError("You already have leave booked in this period.")
        return cleaned