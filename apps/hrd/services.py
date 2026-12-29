"""Check in and check out. The only code that writes attendance for self-service."""
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.admins import is_admin
from apps.core.notifications import notify, withdraw

from . import leave as leave_days
from .models import Attendance, Candidate, Employee, JobOpening, LeaveRequest, LeaveType, Payslip


class AttendanceRefused(Exception):
    pass


def check_in(employee, *, now=None):
    now = now or timezone.now()
    if employee.has_left:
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



class LeaveRefused(Exception):
    pass


def _locked_leave(pk):
    """Read the request again, inside the lock: someone may have decided since the page was opened."""
    return LeaveRequest.objects.select_for_update().get(pk=pk)


def _decide(leave, status, *, by, note):
    leave.status, leave.reviewed_by, leave.reviewed_at, leave.review_note = status, by, timezone.now(), note
    leave.save()
    notify(
        leave.employee.user,
        f"Your {leave.leave_type.name} from {leave.start_date:%d %b %Y} to {leave.end_date:%d %b %Y} "
        f"was {leave.get_status_display().lower()}.",
        reverse("hrd:my_leave"),
    )
    return leave


@transaction.atomic
def review_leave(pk, *, approve, by, note=""):
    """Approve or reject a request that is still waiting."""
    leave = _locked_leave(pk)
    if leave.status != LeaveRequest.Status.PENDING:
        raise LeaveRefused(f"This request can't be reviewed: it is already {leave.get_status_display().lower()}.")
    if approve and leave.leave_type.over_limit == LeaveType.OverLimit.BLOCK:
        Employee.objects.select_for_update().get(pk=leave.employee_id)  # two approvals at once: the second one waits and counts the first
        others = leave_days.booked(leave.employee, leave.leave_type, leave_days.APPROVED)
        problem = leave_days.too_much(leave.leave_type, others, leave.start_date, leave.end_date)
        if problem:
            raise LeaveRefused(f"Not approved: that is {problem}. HR can change the limit under Leave types.")
    status = LeaveRequest.Status.APPROVED if approve else LeaveRequest.Status.REJECTED
    return _decide(leave, status, by=by, note=note.strip())


@transaction.atomic
def cancel_own_leave(pk):
    """The person takes back a request nobody has decided on yet."""
    leave = _locked_leave(pk)
    if leave.status == LeaveRequest.Status.APPROVED:
        raise LeaveRefused("This leave is already approved. Ask HR to cancel it.")
    if leave.status != LeaveRequest.Status.PENDING:
        raise LeaveRefused(f"This request is already {leave.get_status_display().lower()}.")
    leave.status = LeaveRequest.Status.CANCELLED
    leave.save()
    return leave


@transaction.atomic
def cancel_approved_leave(pk, *, by, reason):
    """HR takes back approved leave. The days count as unused again; the audit log keeps who approved it."""
    leave = _locked_leave(pk)
    if leave.status != LeaveRequest.Status.APPROVED:
        raise LeaveRefused(f"Only approved leave can be cancelled here. This request is {leave.get_status_display().lower()}.")
    if not reason.strip():
        raise LeaveRefused("Say why the leave is being cancelled.")
    return _decide(leave, LeaveRequest.Status.CANCELLED, by=by, note=reason.strip())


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
        if slip.net < 0:  # a draft from before this rule existed
            raise PayslipRefused("Net pay is below zero. Correct the figures first.")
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
    employee = Employee.objects.select_for_update(of=("self",)).select_related("user").get(pk=employee_pk)
    check_can_set_role(employee, by)
    if not roles_hr_can_give().filter(pk=role.pk).exists():
        raise RoleRefused("HR cannot give that role.")
    employee.user.groups.set([role])  # one role per person, as on the Users page
    notify(employee.user, f"Your role is now {role.name}.", reverse("core:dashboard"))
    return employee


def _turn_off_login(user, by):
    """(went well, what to tell HR)."""
    if user.pk == by.pk:
        return False, "This is your own login, so it is still on. Ask an admin to turn it off on the Users page."
    if is_admin(user):
        return False, f"The login {user.username} can manage users, so it is still ON. Ask an admin to turn it off on the Users page."
    user.is_active = False  # an open session ends too, at the next click
    user.save(update_fields=["is_active"])
    return True, f"The login {user.username} is now off."


@transaction.atomic
def settle_login(employee, *, by, before=None):
    """Call right after saving an employee; `before` is the record as it was. Someone who leaves
    loses their login. Someone who comes back does not get it back by itself: an admin decides.
    Returns a list of (went well, message) to show."""
    just_left = employee.has_left and not (before and before.has_left)
    newly_linked = before is None or before.user_id != employee.user_id
    logins = {}
    if employee.has_left and (just_left or newly_linked):
        logins[employee.user_id] = employee.user
    if just_left and before:
        logins[before.user_id] = before.user  # unlinking the login in the same save is no way around it
    notes = [_turn_off_login(user, by) for user in logins.values() if user and user.is_active]
    if before and before.has_left and not employee.has_left and employee.user and not employee.user.is_active:
        notes.append((False, f"The login {employee.user.username} is still off. An admin can turn it on again on the Users page."))
    return notes
