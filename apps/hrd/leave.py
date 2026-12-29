"""How many leave days someone has left, and whether a request goes over. Only reads, never saves.

Leave that runs into a new year counts for each year separately."""
from datetime import date

from .models import LeaveRequest

WAITING = LeaveRequest.Status.PENDING
APPROVED = LeaveRequest.Status.APPROVED


def days_in_year(start, end, year):
    """How many days of start..end fall in this year."""
    first, last = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
    return max((last - first).days + 1, 0)


def taken(leaves, year):
    return sum(days_in_year(leave.start_date, leave.end_date, year) for leave in leaves)


def too_much(leave_type, others, start, end):
    """None when it fits next to the other leave of this type, else a sentence about the first year that goes over."""
    for year in range(start.year, end.year + 1):
        asked = days_in_year(start, end, year)
        left = max(leave_type.days_per_year - taken(others, year), 0)
        if asked > left:
            return f"{asked} day{'s' if asked != 1 else ''} of {leave_type.name} in {year}, with {left} left"
    return None


def booked(employee, leave_type, *statuses):
    return list(LeaveRequest.objects.filter(employee=employee, leave_type=leave_type, status__in=statuses))


def balances(employee, leave_types, year):
    """The boxes on My leave."""
    mine = list(employee.leave_requests.filter(status__in=[WAITING, APPROVED]))
    rows = []
    for kind in leave_types:
        used, waiting = (taken([m for m in mine if m.leave_type_id == kind.pk and m.status == status], year) for status in (APPROVED, WAITING))
        rows.append({"type": kind, "used": used, "waiting": waiting, "left": kind.days_per_year - used})
    return rows


def mark_too_much(requests):
    """For the approver: put .too_much on each waiting request, compared with what is already approved."""
    requests = list(requests)
    approved = {}
    for leave in LeaveRequest.objects.filter(status=APPROVED, employee__in={r.employee_id for r in requests}):
        approved.setdefault((leave.employee_id, leave.leave_type_id), []).append(leave)
    for r in requests:
        r.too_much = too_much(r.leave_type, approved.get((r.employee_id, r.leave_type_id), []), r.start_date, r.end_date)
    return requests
