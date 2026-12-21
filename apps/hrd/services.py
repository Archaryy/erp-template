"""Check in and check out. The only code that writes attendance for self-service."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Attendance, Employee, Payslip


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


def publish_payslip(pk):
    """Draft -> published: from now on the employee can see it, and it can no longer be edited."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.DRAFT:
            raise PayslipRefused("This payslip is already published.")
        slip.status = Payslip.Status.PUBLISHED
        slip.save(update_fields=["status"])
        return slip


def unpublish_payslip(pk):
    """Published -> draft, to correct a mistake. The employee stops seeing it until it is published again."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.PUBLISHED:
            raise PayslipRefused("This payslip is still a draft.")
        slip.status = Payslip.Status.DRAFT
        slip.save(update_fields=["status"])
        return slip


def delete_payslip(pk):
    """Only drafts can be deleted; a published payslip must be sent back to draft first."""
    with transaction.atomic():
        slip = _locked_payslip(pk)
        if slip.status != Payslip.Status.DRAFT:
            raise PayslipRefused("Only a draft can be deleted. Send it back to draft first.")
        slip.delete()
