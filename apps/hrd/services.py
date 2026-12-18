"""Check in and check out. The only code that writes attendance for self-service."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Attendance, Employee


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
