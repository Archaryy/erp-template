import re
import secrets

from django import forms
from django.contrib.auth.models import Group, User
from django.db import transaction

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

class EmployeeCreateForm(EmployeeForm):
    """Add-employee form, with an optional 'create a login' section."""

    create_login = forms.BooleanField(required=False, label="Create a login for this person")
    role = forms.ModelChoiceField(
        queryset=Group.objects.none(), required=False,
        empty_label="(Employee)", label="Login role",
    )

    def __init__(self, *args, can_create_login=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.can_create_login = can_create_login
        self.created_login = None
        if can_create_login:
            # Never offer roles that can manage users: HR can't create admins.
            self.fields["role"].queryset = (
                Group.objects.exclude(permissions__codename="manage_users").order_by("name")
            )
        else:
            del self.fields["create_login"]
            del self.fields["role"]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("create_login") and cleaned.get("user"):
            self.add_error("user", "Pick an existing login OR tick 'Create a login', not both.")
        return cleaned

    def _unique_username(self):
        local = self.cleaned_data["email"].split("@")[0].lower()
        base = re.sub(r"[^\w.@+-]", "", local)[:30] or "user"
        username, n = base, 1
        while User.objects.filter(username__iexact=username).exists():
            n += 1
            username = f"{base}{n}"
        return username

    def save(self, commit=True):
        if not (self.can_create_login and self.cleaned_data.get("create_login")):
            return super().save(commit=commit)
        with transaction.atomic():
            password = secrets.token_urlsafe(9)
            username = self._unique_username()
            user = User.objects.create_user(
                username=username,
                email=self.cleaned_data["email"],
                password=password,
                first_name=self.cleaned_data["first_name"],
                last_name=self.cleaned_data["last_name"],
            )
            role = self.cleaned_data.get("role") or Group.objects.filter(name="Employee").first()
            if role:
                user.groups.add(role)
            self.instance.user = user
            employee = super().save(commit=commit)
        self.created_login = (username, password)
        return employee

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