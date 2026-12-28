"""Reading attendance: the daily list and the monthly report for HR."""
import calendar
from datetime import date, timedelta

from django.db.models import Count, DurationField, ExpressionWrapper, F, Q, Sum

from apps.core.params import whole_number

from .models import Attendance, Employee, LeaveRequest

LEFT = [Employee.Status.RESIGNED, Employee.Status.TERMINATED]


def parse_day(text, default):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return default


def parse_month(text, default):
    """'2026-12' becomes 1 Dec 2026; anything else becomes the default (the 1st of this month)."""
    try:
        year, month = text.split("-")
        return date(int(year), int(month), 1)
    except (AttributeError, TypeError, ValueError):
        return default


def month_bounds(first):
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return last, (last + timedelta(days=1)), (first - timedelta(days=1)).replace(day=1)


def hours_of(delta):
    return round(delta.total_seconds() / 3600, 2) if delta else 0


def people_for(day_start, day_end, q="", department=""):
    """Who belongs on a list for this period: working here, hired by then, or who has records in it."""
    people = (
        Employee.objects.select_related("department")
        .filter(hire_date__lte=day_end)
        .filter(~Q(status__in=LEFT) | Q(attendance__work_date__range=(day_start, day_end)))
        .distinct()
    )
    if q:
        people = people.filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(employee_number__icontains=q)
        )
    if whole_number(department):
        people = people.filter(department_id=department)
    return people


def day_rows(day, q="", department=""):
    """One row per person: present (with times), on approved leave, weekend, or no check-in."""
    records = {r.employee_id: r for r in Attendance.objects.filter(work_date=day)}
    on_leave = set(
        LeaveRequest.objects.filter(
            status=LeaveRequest.Status.APPROVED, start_date__lte=day, end_date__gte=day
        ).values_list("employee_id", flat=True)
    )
    rows = []
    for person in people_for(day, day, q, department):
        record = records.get(person.pk)
        if record:
            state = "present"
        elif person.pk in on_leave:
            state = "leave"
        elif day.weekday() >= 5:
            state = "weekend"
        else:
            state = "none"
        rows.append({"employee": person, "record": record, "state": state})
    return rows


def month_summary(employee, first):
    """One person's month: their records, days present, hours worked, days missing a check-out."""
    last, _next, _prev = month_bounds(first)
    records = list(employee.attendance.filter(work_date__range=(first, last)).order_by("work_date"))
    return {
        "records": records,
        "days": len(records),
        "hours": sum((r.hours or 0 for r in records), 0),
        "open": sum(r.check_out is None for r in records),
    }


def month_rows(first, q="", department=""):
    last, _next, _prev = month_bounds(first)
    worked = ExpressionWrapper(F("check_out") - F("check_in"), output_field=DurationField())
    totals = {
        row["employee"]: row
        for row in Attendance.objects.filter(work_date__range=(first, last))
        .order_by().values("employee")
        .annotate(days=Count("id"), open=Count("id", filter=Q(check_out__isnull=True)), worked=Sum(worked))
    }
    rows = []
    for person in people_for(first, last, q, department):
        t = totals.get(person.pk, {})
        rows.append({
            "employee": person,
            "days": t.get("days", 0),
            "open": t.get("open", 0),
            "hours": hours_of(t.get("worked")),
        })
    return rows
