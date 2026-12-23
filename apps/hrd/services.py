"""Check in and check out. The only code that writes attendance for self-service."""
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.notifications import notify, withdraw

from .models import Attendance, Candidate, Employee, JobOpening, Payslip


class AttendanceRefused(Exception):
    pass


def check_in(employee, *, now=None):
    now = now or timezone.now()
    if employee.status in (Employee.Status.RESIGNED, Employee.Status.TERMINATED):
        raise AttendanceRefused("This employee no longer works here.")
    try:
        # The database allows one row per person per day, so a double click can't make two.
        with transaction.atomic():
            return Attendance.objects.create(
                employee=employee, work_date=timezone.localdate(now), check_in=now,
            )
    except IntegrityError:
        raise AttendanceRefused("You have already checked in today.")


@transaction.atomic
def check_out(employee, *, now=None):
    now = now or timezone.now()
    record = (
        Attendance.objects.select_for_update()
        .filter(employee=employee, work_date=timezone.localdate(now))
        .first()
    )
    if record is None:
        raise AttendanceRefused("Check in first.")
    if record.check_out is not None:
        raise AttendanceRefused("You have already checked out today.")
    record.check_out = now
    record.save()
    return record



class PayslipRefused(Exception):
    pass


def _locked_payslip(pk):
    return Payslip.objects.select_for_update().get(pk=pk)


def _payslip_url(slip):
    return reverse("hrd:payslip_detail", args=[slip.pk])


def publish_payslip(pk):
    """Draft -> published: from now on the employee can see it, and it can no longer be edited."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.DRAFT:
            raise PayslipRefused("This payslip is already published.")
        slip.status = Payslip.Status.PUBLISHED
        slip.save(update_fields=["status"])
        # No amount in the message: the figures stay on the payslip itself.
        notify(slip.employee.user, f"Your payslip for {slip.month:%B %Y} is ready.", _payslip_url(slip))
        return slip


def unpublish_payslip(pk):
    """Published -> draft, to correct a mistake. The employee stops seeing it until it is published again."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.PUBLISHED:
            raise PayslipRefused("This payslip is still a draft.")
        slip.status = Payslip.Status.DRAFT
        slip.save(update_fields=["status"])
        withdraw(slip.employee.user, _payslip_url(slip))  # the link would only show a 404 now
        return slip


def delete_payslip(pk):
    """Only drafts can be deleted; a published payslip must be sent back to draft first."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.DRAFT:
            raise PayslipRefused("Only a draft can be deleted. Send it back to draft first.")
        slip.delete()


class CandidateRefused(Exception):
    pass


# Where a candidate may go from each stage. The last two rows undo a mistake.
STAGE_MOVES = {
    Candidate.Stage.APPLIED: [Candidate.Stage.INTERVIEW, Candidate.Stage.REJECTED],
    Candidate.Stage.INTERVIEW: [Candidate.Stage.OFFER, Candidate.Stage.REJECTED],
    Candidate.Stage.OFFER: [Candidate.Stage.HIRED, Candidate.Stage.REJECTED],
    Candidate.Stage.HIRED: [Candidate.Stage.OFFER],
    Candidate.Stage.REJECTED: [Candidate.Stage.APPLIED],
}


def move_candidate(pk, stage):
    """Move a candidate to another stage, one allowed step at a time."""
    with transaction.atomic():
        # Lock the opening, not only the candidate: two hires at once must not go over the headcount.
        opening = JobOpening.objects.select_for_update().get(candidates__pk=pk)
        candidate = Candidate.objects.select_for_update().get(pk=pk)
        if opening.status == JobOpening.Status.CLOSED:
            raise CandidateRefused("This opening is closed. Reopen it first.")
        if stage not in STAGE_MOVES[candidate.stage]:
            raise CandidateRefused(f"{candidate.full_name} cannot make that move from {candidate.get_stage_display()}.")
        if candidate.employee_id:
            raise CandidateRefused(f"{candidate.full_name} already has an employee record. Change that record instead.")
        if stage == Candidate.Stage.HIRED and opening.hired_count >= opening.headcount:
            raise CandidateRefused("Everyone needed for this opening is already hired. Raise \"People needed\" first.")
        candidate.stage = stage
        candidate.save(update_fields=["stage"])
        return candidate


def check_can_become_employee(candidate):
    if candidate.stage != Candidate.Stage.HIRED:
        raise CandidateRefused("Only a hired candidate can become an employee.")
    if candidate.employee_id:
        raise CandidateRefused(f"{candidate.full_name} already has an employee record.")


def create_employee_from(candidate_pk, save_employee):
    """Save the new employee and link it to the candidate: both happen, or neither does."""
    with transaction.atomic():
        candidate = Candidate.objects.select_for_update().get(pk=candidate_pk)
        check_can_become_employee(candidate)
        candidate.employee = save_employee()
        candidate.save(update_fields=["employee"])
        return candidate.employee


class RoleRefused(Exception):
    """Why HR cannot change this login's role."""


def roles_hr_can_give():
    """Every role except those that can manage users: HR never makes admins."""
    return Group.objects.exclude(permissions__codename="manage_users").order_by("name")


def check_can_set_role(employee, by):
    user = employee.user
    if user is None:
        raise RoleRefused("This employee has no login yet.")
    if user.pk == by.pk:
        raise RoleRefused("You cannot change your own role.")
    # A fresh copy: has_perm remembers old answers on the same object.
    if User.objects.get(pk=user.pk).has_perm("core.manage_users"):
        raise RoleRefused("This person can manage users. Only an admin can change their role, on the Users page.")


@transaction.atomic
def set_login_role(employee_pk, role, *, by):
    employee = Employee.objects.select_for_update().select_related("user").get(pk=employee_pk)
    check_can_set_role(employee, by)
    if not roles_hr_can_give().filter(pk=role.pk).exists():
        raise RoleRefused("HR cannot give that role.")
    employee.user.groups.set([role])  # one role per person, as on the Users page
    notify(employee.user, f"Your role is now {role.name}.", reverse("core:dashboard"))
    return employee
