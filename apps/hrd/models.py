from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.utils import timezone
from django.db.models.functions import Lower

class Department(models.Model):
    name = models.CharField(max_length=100, unique= True)
    description = models.TextField(max_length=250, blank=True)
    is_active = models.BooleanField(default=True)
    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

class Position(models.Model):
    title = models.CharField(max_length=100)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="positions")
    description = models.TextField(max_length=250, blank=True)
    is_managerial = models.BooleanField(
        default=False, verbose_name="Manager level",
        help_text="People in this position can be picked as someone's manager.",
    )
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["department__name", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["department", "title"],
                name="unique_position_per_department",
            )
        ]
    
    def __str__(self):
        return f"{self.title} ({self.department})"


class Employee(models.Model):
    class Status(models.TextChoices):
        PROBATION = "probation", "On probation"
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On leave"
        RESIGNED = "resigned", "Resigned"
        TERMINATED = "terminated", "Terminated"

    employee_number = models.CharField(max_length=20, unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=30, blank=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="employees")
    position = models.ForeignKey(Position, on_delete=models.PROTECT, related_name="employees")
    manager = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="reports")
    hire_date = models.DateField(blank=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROBATION)
    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        permissions = [("create_employee_login", "Can create a login account for an employee")]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def has_left(self):
        return self.status in (self.Status.RESIGNED, self.Status.TERMINATED)

    def __str__(self):
        return f"{self.employee_number} {self.full_name}"
    
class LeaveType(models.Model):
    class OverLimit(models.TextChoices):
        WARN = "warn", "Warn: they can still ask, the approver sees it"
        BLOCK = "block", "Block: it cannot be asked for or approved"

    name = models.CharField(max_length=100, unique=True)
    days_per_year = models.PositiveSmallIntegerField(default=12)
    over_limit = models.CharField(
        "more days than they have left", max_length=10, choices=OverLimit.choices, default=OverLimit.WARN,
    )
    is_paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        
        return self.name

class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="leave_requests")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="requests")
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("approve_leaverequest", "Can approve or reject leave requests")]

    @property
    def days(self):
        """Calendar days, weekends included (working-day rules come later)."""
        return (self.end_date - self.start_date).days + 1

    def __str__(self):
        return f"{self.employee.full_name}: {self.leave_type} {self.start_date} to {self.end_date}"

class Attendance(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="attendance")
    work_date = models.DateField(default=timezone.localdate)
    check_in = models.DateTimeField()
    check_out = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-work_date", "employee__last_name"]
        constraints = [
            models.UniqueConstraint(fields=["employee", "work_date"], name="one_attendance_per_day")
        ]
        permissions = [("view_all_attendance", "Can see everyone's attendance, not only their own")]

    @property
    def hours(self):
        """Hours worked as a number like 8.5, or None while they are still checked in."""
        if self.check_out is None:
            return None
        return round((self.check_out - self.check_in).total_seconds() / 3600, 2)

    def __str__(self):
        return f"{self.employee.full_name} {self.work_date}"

class Payslip(models.Model):
    """One payslip = one employee, one month. Figures are typed in by HR and then frozen."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"          # HR is still working on it; the employee cannot see it
        PUBLISHED = "published", "Published"  # the employee can now see it

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payslips")
    month = models.DateField()
    base_salary = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    allowances = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-month", "employee__last_name"]
        constraints = [
            models.UniqueConstraint(fields= ["employee", "month"], name="one_payslip_per_month"),
            # Without this, 1 March and 15 March would count as two different months.
            models.CheckConstraint(condition=models.Q(month__day=1), name="payslip_month_is_first_day"),
            models.CheckConstraint(
                condition=models.Q(base_salary__gte=0, allowances__gte=0, deductions__gte=0),
                name="payslip_amounts_not_negative",
            ),
        ]
        permissions = [("view_all_payslips", "Can see everyone's payslips, not only their own")]

    @property
    def net(self):
        return self.base_salary + self.allowances - self.deductions

    def clean(self):
        figures = (self.base_salary, self.allowances, self.deductions)
        if None not in figures and self.net < 0:  # None: that field already has its own error
            raise ValidationError({"deductions": "Deductions are more than the salary and allowances together. Net pay cannot be below zero."})

    def __str__(self):
        return f"{self.employee.full_name} {self.month:%Y-%m}"


class JobOpening(models.Model):
    """One opening = we are hiring for one position. Candidates are attached to it."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ON_HOLD = "on_hold", "On hold"
        CLOSED = "closed", "Closed"

    position = models.ForeignKey(Position, on_delete=models.PROTECT, related_name="openings")
    headcount = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    opened_on = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-opened_on", "position__title"]

    @property
    def hired_count(self):
        return self.candidates.filter(stage=Candidate.Stage.HIRED).count()

    def __str__(self):
        return f"{self.position.title} ({self.get_status_display()})"


class Candidate(models.Model):
    """One person applying for one opening. The stage only changes through services.move_candidate."""

    class Stage(models.TextChoices):
        APPLIED = "applied", "Applied"
        INTERVIEW = "interview", "Interview"
        OFFER = "offer", "Offer"
        HIRED = "hired", "Hired"
        REJECTED = "rejected", "Rejected"

    opening = models.ForeignKey(JobOpening, on_delete=models.PROTECT, related_name="candidates")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.APPLIED)
    note = models.TextField(blank=True)
    # Filled in when HR creates the employee record for someone who was hired.
    employee = models.OneToOneField(
        Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name="candidate"
    )
    applied_on = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["applied_on", "pk"]
        constraints = [
            # Lower: Ann@x.com and ann@x.com are the same person.
            models.UniqueConstraint("opening", Lower("email"), name="one_application_per_opening")
        ]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return f"{self.full_name} ({self.get_stage_display()})"
