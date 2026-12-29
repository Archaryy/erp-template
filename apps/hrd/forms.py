import re
import secrets
from datetime import date, datetime

from django import forms
from django.contrib.auth.models import Group, User
from django.db import transaction
from django.db.models import Q
from django.urls import reverse_lazy
from django.utils import timezone

from apps.core import passwords
from apps.core.params import whole_number

from . import leave as leave_days
from .models import (
    Attendance, Candidate, Department, Employee, JobOpening, LeaveRequest, LeaveType, Payslip, Position,
)


def active_or_current(queryset, current_pk):
    """Active records, plus the one already chosen (so editing never loses it)."""
    return queryset.filter(Q(is_active=True) | Q(pk=current_pk))


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "description", "is_active"]


class PositionForm(forms.ModelForm):
    class Meta:
        model = Position
        fields = ["title", "department", "description", "is_managerial", "is_active"]


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            "employee_number", "first_name", "last_name", "email", "phone",
            "department", "position", "manager", "hire_date", "status", "user",
        ]
        widgets = {
            "hire_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            # When the department changes, ask the server for that department's positions.
            "department": forms.Select(attrs={
                "hx-get": reverse_lazy("hrd:position_options"),
                "hx-target": "#id_position",
                "hx-trigger": "change",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance

        self.fields["department"].queryset = active_or_current(
            Department.objects.all(), current.department_id
        )

        # Positions: only those of the chosen department.
        dept_id = (
            self.data.get("department")
            or self.initial.get("department")
            or current.department_id
        )
        if whole_number(dept_id):
            self.fields["position"].queryset = active_or_current(
                Position.objects.filter(department_id=dept_id), current.position_id
            )
        else:
            self.fields["position"].queryset = Position.objects.none()
        # Same blank label as the HTMX-swapped list (hrd/_position_options.html).
        self.fields["position"].empty_label = "---------"

        # Managers: people still working here whose position is manager level,
        # never the person themselves. The manager already chosen always stays
        # in the list, so editing an old record never silently drops them.
        managers = Employee.objects.filter(position__is_managerial=True).exclude(
            status__in=[Employee.Status.RESIGNED, Employee.Status.TERMINATED]
        )
        if current.manager_id:
            managers = Employee.objects.filter(Q(pk__in=managers) | Q(pk=current.manager_id))
        if current.pk:
            managers = managers.exclude(pk=current.pk)
        self.fields["manager"].queryset = managers.select_related("position")
        self.fields["manager"].help_text = (
            "Only people in manager-level positions are listed (set that on the Positions page)."
        )

        self.fields["status"].help_text = "Resigned and Terminated also turn off this person's login."

        # Logins: only those not yet linked to an employee.
        users = User.objects.filter(employee__isnull=True)
        if current.user_id:
            users = User.objects.filter(Q(employee__isnull=True) | Q(pk=current.user_id))
        self.fields["user"].queryset = users.order_by("username")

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

    def __init__(self, *args, can_create_login=False, created_by=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.can_create_login = can_create_login
        self.created_by = created_by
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
        if cleaned.get("create_login") and cleaned.get("status") in (Employee.Status.RESIGNED, Employee.Status.TERMINATED):
            self.add_error("create_login", "Someone who has left cannot get a login.")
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
            # HR knows this password, so the person must replace it at first login.
            passwords.require_new_password(user, by=self.created_by)
            self.instance.user = user
            employee = super().save(commit=commit)
        self.created_login = (username, password)
        return employee


class LoginRoleForm(forms.Form):
    role = forms.ModelChoiceField(queryset=Group.objects.none(), label="New role")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import roles_hr_can_give
        self.fields["role"].queryset = roles_hr_can_give()


class LeaveTypeForm(forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ["name", "days_per_year", "over_limit", "is_paid", "is_active"]


class LeaveRequestForm(forms.ModelForm):
    """The employee is NOT a field: it is set from the logged-in user."""

    # Only on the page after a warning, see clean().
    send_anyway = forms.BooleanField(required=False, label="Send it anyway")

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
        if not self.is_bound:
            del self.fields["send_anyway"]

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
        if not self._check_days_left(cleaned):
            del self.fields["send_anyway"]  # nothing to confirm, so no box
        return cleaned

    def _check_days_left(self, cleaned):
        """Requests still waiting count too, or two of them could slip through. True = the "Send it anyway" box is needed."""
        kind, start, end = (cleaned.get(name) for name in ("leave_type", "start_date", "end_date"))
        if not (kind and start and end) or end < start:
            return False
        others = leave_days.booked(self.employee, kind, leave_days.WAITING, leave_days.APPROVED)
        problem = leave_days.too_much(kind, others, start, end)
        if problem is None:
            return False
        if kind.over_limit == LeaveType.OverLimit.BLOCK:
            self.add_error(None, f"That is {problem} (requests still waiting count too). Choose fewer days or ask HR.")
            return False
        if not cleaned.get("send_anyway"):
            self.add_error("send_anyway", f"That is {problem} (requests still waiting count too). Tick the box to ask anyway.")
        return True


class AttendanceCorrectionForm(forms.Form):
    """HR fixes a missing or wrong record, or adds a day the person forgot. A reason is required."""

    work_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Date")
    check_in = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"), label="Checked in at")
    check_out = forms.TimeField(
        required=False, widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        label="Checked out at", help_text="Leave empty if they have not checked out.",
    )
    note = forms.CharField(max_length=200, label="Reason for the correction",
                           help_text="Shown on the record, e.g. \"Forgot to check out, confirmed by manager\".")

    def __init__(self, *args, employee, instance=None, **kwargs):
        self.employee = employee
        self.instance = instance
        super().__init__(*args, **kwargs)
        if instance:
            # Editing keeps the day fixed: a record that moved days would be a different record.
            del self.fields["work_date"]
            self.initial.update({
                "check_in": timezone.localtime(instance.check_in).time().replace(second=0, microsecond=0),
                "check_out": instance.check_out and timezone.localtime(instance.check_out).time().replace(second=0, microsecond=0),
            })
        else:
            self.initial.setdefault("work_date", timezone.localdate())

    def clean(self):
        data = super().clean()
        day = self.instance.work_date if self.instance else data.get("work_date")
        if day is None:
            return data
        if day > timezone.localdate():
            raise forms.ValidationError("That date is in the future.")
        check_in, check_out = data.get("check_in"), data.get("check_out")
        if check_in and check_out and check_out <= check_in:
            self.add_error("check_out", "Check-out must be after check-in (a shift can't cross midnight yet).")
        if not self.instance and Attendance.objects.filter(employee=self.employee, work_date=day).exists():
            self.add_error("work_date", "There is already a record for that day. Edit it instead.")
        data["_day"] = day
        return data

    def _moment(self, day, clock):
        return timezone.make_aware(datetime.combine(day, clock)) if clock else None

    def save(self):
        data = self.cleaned_data
        record = self.instance or Attendance(employee=self.employee, work_date=data["_day"])
        record.check_in = self._moment(data["_day"], data["check_in"])
        record.check_out = self._moment(data["_day"], data["check_out"])
        record.note = data["note"]
        record.save()
        return record



class PayslipForm(forms.ModelForm):
    month = forms.DateField(
        input_formats=["%Y-%m"],
        widget=forms.DateInput(format="%Y-%m", attrs={"type": "month"}),
        help_text="Stored as the 1st of the month.",
    )

    class Meta:
        model = Payslip
        fields = ["employee", "month", "base_salary", "allowances", "deductions", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        left = [Employee.Status.RESIGNED, Employee.Status.TERMINATED]
        current = self.instance.employee_id
        self.fields["employee"].queryset = Employee.objects.filter(
            Q(pk=current) | ~Q(status__in=left)
        )
        if self.instance.pk:
            # Who and which month never change; to fix those, delete the draft and start again.
            self.fields["employee"].disabled = True
            self.fields["month"].disabled = True


class JobOpeningForm(forms.ModelForm):
    class Meta:
        model = JobOpening
        fields = ["position", "headcount", "description", "status", "opened_on"]
        labels = {"headcount": "People needed"}
        widgets = {"opened_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A retired position can't get a new opening, but an old opening keeps its own.
        self.fields["position"].queryset = active_or_current(
            Position.objects.select_related("department"), self.instance.position_id
        )

    def clean_headcount(self):
        headcount = self.cleaned_data["headcount"]
        if self.instance.pk and headcount < self.instance.hired_count:
            raise forms.ValidationError(f"{self.instance.hired_count} already hired, so it can't be lower than that.")
        return headcount


class CandidateForm(forms.ModelForm):
    """The stage is not here on purpose: it moves with the buttons, which check the rules."""

    class Meta:
        model = Candidate
        fields = ["first_name", "last_name", "email", "phone", "applied_on", "note"]
        widgets = {"applied_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_email(self):
        email = self.cleaned_data["email"]
        same = Candidate.objects.filter(opening=self.instance.opening, email__iexact=email).exclude(pk=self.instance.pk)
        if same.exists():
            raise forms.ValidationError("Someone with this email already applied for this opening.")
        return email
