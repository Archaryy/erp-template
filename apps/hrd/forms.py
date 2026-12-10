from django import forms

from .models import Department, Employee, Position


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