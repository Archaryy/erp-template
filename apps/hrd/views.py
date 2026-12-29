from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    AttendanceCorrectionForm, CandidateForm,
    DepartmentForm, EmployeeCreateForm, EmployeeForm, LeaveRequestForm,
    JobOpeningForm, LeaveTypeForm, LoginRoleForm, PayslipForm, PositionForm,
)
from .models import Attendance, Candidate, Department, Employee, JobOpening, LeaveRequest, LeaveType, Payslip, Position
from .leave import balances, mark_too_much
from .attendance import day_rows, hours_of, month_bounds, month_rows, month_summary, parse_day, parse_month
from .rules import can_cancel_approved, can_review, can_see_payslip, leave_approvers
from .services import (
    STAGE_MOVES, AttendanceRefused, CandidateRefused, LeaveRefused, PayslipRefused, RoleRefused,
    cancel_approved_leave, cancel_own_leave, review_leave,
    check_can_set_role, set_login_role,
    check_can_become_employee, check_in, check_out, create_employee_from,
    delete_payslip, move_candidate, publish_payslip, settle_login, unpublish_payslip,
)
from apps.core.models import CompanyProfile
from apps.core import csv_tools
from apps.core.notifications import notify
from apps.core.pagination import keep_filters, paginate
from apps.core.params import whole_number

@login_required
@permission_required("hrd.view_department", raise_exception=True)
def department_list(request):
    return render(request, "hrd/department_list.html", {"departments": Department.objects.all()})


@login_required
@permission_required("hrd.add_department", raise_exception=True)
def department_create(request):
    form = DepartmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Department created.")
        return redirect("hrd:department_list")
    return render(request, "hrd/department_form.html", {"form": form, "title": "Add department"})


@login_required
@permission_required("hrd.change_department", raise_exception=True)
def department_edit(request, pk):
    department = get_object_or_404(Department, pk=pk)
    form = DepartmentForm(request.POST or None, instance=department)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Department updated.")
        return redirect("hrd:department_list")
    return render(
        request,
        "hrd/department_form.html",
        {"form": form, "title": f"Edit {department.name}"},
    )
    
@login_required
@permission_required("hrd.view_position", raise_exception=True)
def position_list(request):
    positions = Position.objects.select_related("department")
    return render(request, "hrd/position_list.html", {"positions": positions})

@login_required
@permission_required("hrd.add_position", raise_exception=True)
def position_create(request):
    form = PositionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Position created.")
        return redirect("hrd:position_list")
    return render(request, "hrd/position_form.html", {"form": form, "title": "Add position"})

@login_required
@permission_required("hrd.change_position", raise_exception=True)
def position_edit(request, pk):
    position = get_object_or_404(Position, pk=pk)
    form = PositionForm(request.POST or None, instance=position)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Position updated.")
        return redirect("hrd:position_list")
    return render(
        request,
        "hrd/position_form.html",
        {"form": form, "title": f"Edit {position.title}"},
    )

@login_required
@permission_required("hrd.view_employee", raise_exception=True)
def employee_list(request):
    employees = Employee.objects.select_related("department", "position")
    q = request.GET.get("q", "").strip()
    dept = request.GET.get("department", "")
    status = request.GET.get("status", "")
    if q:
        employees = employees.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(employee_number__icontains=q)
            | Q(email__icontains=q)
        )
    if whole_number(dept):
        employees = employees.filter(department_id=dept)
    if status in Employee.Status.values:
        employees = employees.filter(status=status)
    if request.GET.get("export") == "csv":
        # The same columns the import reads, so a file can go out to Excel and come back in.
        return csv_tools.export("employees", [
            ("employee_number", lambda e: e.employee_number), ("first_name", lambda e: e.first_name),
            ("last_name", lambda e: e.last_name), ("email", lambda e: e.email), ("phone", lambda e: e.phone),
            ("department", lambda e: e.department.name), ("position", lambda e: e.position.title),
            ("manager", lambda e: e.manager.employee_number if e.manager else ""),
            ("hire_date", lambda e: e.hire_date.isoformat()), ("status", lambda e: e.status),
        ], employees.select_related("manager"))
    page = paginate(request, employees)
    return render(request, "hrd/employee_list.html", {
        "employees": page,
        "page": page,
        "filters": keep_filters(request),
        "departments": Department.objects.all(),
        "statuses": Employee.Status.choices,
        "q": q,
        "dept": dept,
        "status": status,
    })


@login_required
@permission_required("hrd.view_employee", raise_exception=True)
def employee_detail(request, pk):
    employee = get_object_or_404(
        Employee.objects.select_related("department", "position", "manager", "user"), pk=pk
    )
    role_form, role_refused = None, ""
    if employee.user and request.user.has_perm("hrd.create_employee_login"):
        try:
            check_can_set_role(employee, request.user)
            role_form = LoginRoleForm(initial={"role": employee.user.groups.first()})
        except RoleRefused as problem:
            role_refused = str(problem)
    return render(request, "hrd/employee_detail.html", {
        "employee": employee, "role_form": role_form, "role_refused": role_refused,
    })


@login_required
@permission_required("hrd.create_employee_login", raise_exception=True)
@require_POST
def employee_role(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    form = LoginRoleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Pick a role from the list.")
    else:
        try:
            set_login_role(employee.pk, form.cleaned_data["role"], by=request.user)
            messages.success(request, f"{employee.full_name} now has the role {form.cleaned_data['role'].name}.")
        except RoleRefused as problem:
            messages.error(request, str(problem))
    return redirect("hrd:employee_detail", pk=employee.pk)


def _show_notes(request, notes):
    for went_well, text in notes:
        (messages.success if went_well else messages.error)(request, text)


@login_required
@permission_required("hrd.add_employee", raise_exception=True)
def employee_create(request):
    # Coming from the Users list ("Create employee record"): prefill from that login.
    initial = {}
    user_id = request.GET.get("user", "")
    if whole_number(user_id):
        linked_user = User.objects.filter(pk=user_id, employee__isnull=True).first()
        if linked_user:
            initial = {
                "user": linked_user.pk,
                "first_name": linked_user.first_name,
                "last_name": linked_user.last_name,
                "email": linked_user.email,
            }
    # Coming from a hired candidate ("Create employee"): prefill from the application.
    candidate = None
    if "candidate" in request.GET:
        if not request.user.has_perm("hrd.change_candidate"):
            raise PermissionDenied
        candidate_id = request.GET["candidate"]
        if not whole_number(candidate_id):
            raise Http404
        candidate = get_object_or_404(Candidate.objects.select_related("opening__position"), pk=candidate_id)
        try:
            check_can_become_employee(candidate)
        except CandidateRefused as problem:
            messages.error(request, str(problem))
            return redirect("hrd:opening_detail", pk=candidate.opening_id)
        initial = {
            "first_name": candidate.first_name,
            "last_name": candidate.last_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "department": candidate.opening.position.department_id,
            "position": candidate.opening.position_id,
        }
    form = EmployeeCreateForm(
        request.POST or None,
        initial=initial,
        can_create_login=request.user.has_perm("hrd.create_employee_login"),
        created_by=request.user,
    )
    if request.method == "POST" and form.is_valid():
        if candidate:
            try:
                employee = create_employee_from(candidate.pk, form.save)
            except CandidateRefused as problem:  # a colleague was faster
                messages.error(request, str(problem))
                return redirect("hrd:opening_detail", pk=candidate.opening_id)
        else:
            employee = form.save()
        notes = settle_login(employee, by=request.user)
        if form.created_login:
            username, password = form.created_login
            messages.success(
                request,
                f"Login created for {employee.full_name}. Username: {username} | "
                f"Temporary password: {password} | Shown only once. "
                f"They will be asked to choose their own when they first log in.",
            )
        else:
            messages.success(request, "Employee created.")
        _show_notes(request, notes)
        return redirect("hrd:employee_detail", pk=employee.pk)
    return render(request, "hrd/form.html", {
        "form": form,
        "title": "Add employee",
        "cancel_url": (
            reverse("hrd:opening_detail", args=[candidate.opening_id]) if candidate else reverse("hrd:employee_list")
        ),
    })

@login_required
@permission_required("hrd.change_employee", raise_exception=True)
def employee_edit(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeForm(request.POST or None, instance=employee)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            before = Employee.objects.select_for_update().get(pk=employee.pk)
            employee = form.save()
            notes = settle_login(employee, by=request.user, before=before)
        messages.success(request, "Employee updated.")
        _show_notes(request, notes)
        return redirect("hrd:employee_detail", pk=employee.pk)
    return render(request, "hrd/form.html", {
        "form": form,
        "title": f"Edit {employee.full_name}",
        "cancel_url": reverse("hrd:employee_detail", args=[employee.pk]),
    })


@login_required
@permission_required("hrd.view_leavetype", raise_exception=True)
def leavetype_list(request):
    return render(request, "hrd/leavetype_list.html", {"leavetypes": LeaveType.objects.all()})


@login_required
@permission_required("hrd.add_leavetype", raise_exception=True)
def leavetype_create(request):
    form = LeaveTypeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Leave type created.")
        return redirect("hrd:leavetype_list")
    return render(request, "hrd/form.html", {
        "form": form, "title": "Add leave type",
        "cancel_url": reverse("hrd:leavetype_list"),
    })


@login_required
@permission_required("hrd.change_leavetype", raise_exception=True)
def leavetype_edit(request, pk):
    leavetype = get_object_or_404(LeaveType, pk=pk)
    form = LeaveTypeForm(request.POST or None, instance=leavetype)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Leave type updated.")
        return redirect("hrd:leavetype_list")
    return render(request, "hrd/form.html", {
        "form": form, "title": f"Edit {leavetype.name}",
        "cancel_url": reverse("hrd:leavetype_list"),
    })


def current_employee(user):
    """The Employee record linked to this login, or None."""
    return getattr(user, "employee", None)


@login_required
def my_leave(request):
    employee = current_employee(request.user)
    context = {
        "employee": employee,
        "is_approver": (
            request.user.has_perm("hrd.approve_leaverequest")
            or Employee.objects.filter(manager__user=request.user).exists()
        ),
    }
    if employee:
        context["balances"] = balances(employee, LeaveType.objects.filter(is_active=True), timezone.localdate().year)
        context["leave_requests"] = employee.leave_requests.select_related("leave_type")
    return render(request, "hrd/my_leave.html", context)


@login_required
def leave_create(request):
    employee = current_employee(request.user)
    if employee is None:
        messages.error(request, "Your login is not linked to an employee record. Ask HR.")
        return redirect("hrd:my_leave")
    with transaction.atomic():
        if request.method == "POST":
            Employee.objects.select_for_update().get(pk=employee.pk)  # a double click: the second request waits and counts the first
        form = LeaveRequestForm(request.POST or None, employee=employee)
        sent = request.method == "POST" and form.is_valid()
        if sent:
            leave = form.save(commit=False)
            leave.employee = employee
            leave.save()
            text = (
                f"{employee.full_name} requested {leave.leave_type.name} from {leave.start_date:%d %b %Y} "
                f"to {leave.end_date:%d %b %Y} ({leave.days} day{'s' if leave.days != 1 else ''})."
            )
            for approver in leave_approvers(leave):
                notify(approver, text, reverse("hrd:leave_approvals"))
    if sent:
        messages.success(request, "Leave request sent.")
        return redirect("hrd:my_leave")
    return render(request, "hrd/form.html", {
        "form": form, "title": "Request leave",
        "cancel_url": reverse("hrd:my_leave"),
    })


@login_required
@require_POST
def leave_cancel(request, pk):
    leave = get_object_or_404(LeaveRequest, pk=pk, employee__user=request.user)
    try:
        cancel_own_leave(leave.pk)
        messages.success(request, "Request cancelled.")
    except LeaveRefused as problem:
        messages.error(request, str(problem))
    return redirect("hrd:my_leave")


@login_required
def leave_approvals(request):
    pending = LeaveRequest.objects.filter(
        status=LeaveRequest.Status.PENDING
    ).select_related("employee", "leave_type")
    if not CompanyProfile.load().allow_self_approval:
        pending = pending.exclude(employee__user=request.user)
    if not request.user.has_perm("hrd.approve_leaverequest"):
        pending = pending.filter(employee__manager__user=request.user)
    return render(request, "hrd/leave_approvals.html", {"pending": mark_too_much(pending)})

@login_required
@require_POST
def leave_review(request, pk):
    leave = get_object_or_404(LeaveRequest.objects.select_related("employee__manager"), pk=pk)
    if not can_review(request.user, leave):
        raise PermissionDenied
    action = request.POST.get("action")
    if action not in ("approve", "reject"):
        messages.error(request, "This request can't be reviewed.")
        return redirect("hrd:leave_approvals")
    try:
        leave = review_leave(leave.pk, approve=action == "approve", by=request.user, note=request.POST.get("note", ""))
        messages.success(request, f"Request {leave.get_status_display().lower()}.")
    except LeaveRefused as problem:
        messages.error(request, str(problem))
    return redirect("hrd:leave_approvals")


@login_required
@require_POST
def leave_cancel_approved(request, pk):
    leave = get_object_or_404(LeaveRequest.objects.select_related("employee__manager"), pk=pk)
    if not can_cancel_approved(request.user, leave):
        raise PermissionDenied
    try:
        cancel_approved_leave(leave.pk, by=request.user, reason=request.POST.get("reason", ""))
        messages.success(request, f"{leave.employee.full_name}'s leave is cancelled. The days count as unused again.")
    except LeaveRefused as problem:
        messages.error(request, str(problem))
    return redirect("hrd:leave_all")


@login_required
@permission_required("hrd.view_leaverequest", raise_exception=True)
def leave_all(request):
    leave_requests = LeaveRequest.objects.select_related("employee", "leave_type")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if q:
        leave_requests = leave_requests.filter(
            Q(employee__first_name__icontains=q) | Q(employee__last_name__icontains=q)
            | Q(employee__employee_number__icontains=q)
        )
    if status in LeaveRequest.Status.values:
        leave_requests = leave_requests.filter(status=status)
    page = paginate(request, leave_requests)
    for leave in page:
        leave.can_cancel = leave.status == LeaveRequest.Status.APPROVED and can_cancel_approved(request.user, leave)
    return render(request, "hrd/leave_all.html", {
        "leave_requests": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": LeaveRequest.Status.choices,
        "status": status,
        "q": q,
    })

@login_required
def position_options(request):
    """Returns just the <option> tags for one department (used by HTMX)."""
    user = request.user
    if not (user.has_perm("hrd.add_employee") or user.has_perm("hrd.change_employee")):
        raise PermissionDenied
    dept = request.GET.get("department", "")
    if whole_number(dept):
        positions = Position.objects.filter(department_id=dept, is_active=True)
    else:
        positions = Position.objects.none()
    return render(request, "hrd/_position_options.html", {"positions": positions})


@login_required
def my_profile(request):
    employee = current_employee(request.user)
    if employee is None:
        messages.error(request, "Your login is not linked to an employee record. Ask HR.")
        return redirect("hrd:my_leave")
    return render(request, "hrd/employee_detail.html", {"employee": employee})


@login_required
def my_attendance(request):
    employee = current_employee(request.user)
    context = {"employee": employee}
    if employee:
        today = timezone.localdate()
        records = employee.attendance.all()
        this_month = [r for r in records.filter(work_date__year=today.year, work_date__month=today.month)]
        context.update({
            "today": records.filter(work_date=today).first(),
            "records": records.order_by("-work_date")[:31],
            "days_this_month": len(this_month),
            "hours_this_month": sum((r.hours or 0 for r in this_month), 0),
        })
    return render(request, "hrd/my_attendance.html", context)


def _clock(request, action, done_message):
    employee = current_employee(request.user)
    if employee is None:
        messages.error(request, "Your login is not linked to an employee record yet. Ask HR to link it.")
        return redirect("hrd:my_attendance")
    try:
        record = action(employee)
    except AttendanceRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, done_message.format(time=timezone.localtime(
            record.check_out or record.check_in).strftime("%H:%M")))
    return redirect("hrd:my_attendance")


@login_required
@require_POST
def attendance_check_in(request):
    return _clock(request, check_in, "Checked in at {time}.")


@login_required
@require_POST
def attendance_check_out(request):
    return _clock(request, check_out, "Checked out at {time}.")


def _day_summary(rows):
    return {
        "present": sum(r["state"] == "present" for r in rows),
        "leave": sum(r["state"] == "leave" for r in rows),
        "none": sum(r["state"] == "none" for r in rows),
        "total": len(rows),
    }


@login_required
@permission_required("hrd.view_all_attendance", raise_exception=True)
def attendance_day(request):
    today = timezone.localdate()
    day = parse_day(request.GET.get("date"), today)
    q = request.GET.get("q", "").strip()
    department = request.GET.get("department", "")
    rows = day_rows(day, q, department)
    page = paginate(request, rows)
    filters = request.GET.copy()
    filters.pop("page", None)
    filters.pop("date", None)
    return render(request, "hrd/attendance_day.html", {
        "rows": page, "page": page, "filters": keep_filters(request),
        "extra": filters.urlencode(),
        "day": day, "is_today": day == today,
        "previous_day": day - timedelta(days=1), "next_day": day + timedelta(days=1),
        "summary": _day_summary(rows),
        "q": q, "department": department, "departments": Department.objects.all(),
    })


@login_required
@permission_required("hrd.view_all_attendance", raise_exception=True)
def attendance_month(request):
    first = parse_month(request.GET.get("month"), timezone.localdate().replace(day=1))
    q = request.GET.get("q", "").strip()
    department = request.GET.get("department", "")
    rows = month_rows(first, q, department)
    if request.GET.get("export") == "csv":
        return csv_tools.export(f"attendance-{first:%Y-%m}", [
            ("employee_number", lambda r: r["employee"].employee_number), ("name", lambda r: r["employee"].full_name),
            ("department", lambda r: r["employee"].department.name), ("days", lambda r: r["days"]),
            ("hours", lambda r: r["hours"]), ("missing_check_out", lambda r: r["open"]),
        ], rows)
    _last, next_first, previous_first = month_bounds(first)
    page = paginate(request, rows)
    extra = request.GET.copy()
    extra.pop("page", None)
    extra.pop("month", None)
    return render(request, "hrd/attendance_month.html", {
        "rows": page, "page": page, "filters": keep_filters(request), "extra": extra.urlencode(),
        "month": first, "previous_month": previous_first, "next_month": next_first,
        "q": q, "department": department, "departments": Department.objects.all(),
    })


@login_required
@permission_required("hrd.view_all_attendance", raise_exception=True)
def attendance_employee(request, pk):
    employee = get_object_or_404(Employee.objects.select_related("department"), pk=pk)
    first = parse_month(request.GET.get("month"), timezone.localdate().replace(day=1))
    _last, next_first, previous_first = month_bounds(first)
    return render(request, "hrd/attendance_employee.html", {
        "employee": employee, "month": first,
        "previous_month": previous_first, "next_month": next_first,
        **month_summary(employee, first),
    })


@login_required
@permission_required("hrd.add_attendance", raise_exception=True)
def attendance_add(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    first_of_month = parse_day(request.GET.get("date"), timezone.localdate())
    form = AttendanceCorrectionForm(
        request.POST or None, employee=employee, initial={"work_date": first_of_month},
    )
    back = reverse("hrd:attendance_employee", args=[employee.pk])
    if request.method == "POST" and form.is_valid():
        record = form.save()
        messages.success(request, f"Added {record.work_date} for {employee.full_name}.")
        return redirect(f"{back}?month={record.work_date:%Y-%m}")
    return render(request, "hrd/form.html", {
        "form": form, "title": f"Add a day for {employee.full_name}", "cancel_url": back,
    })


@login_required
@permission_required("hrd.change_attendance", raise_exception=True)
def attendance_edit(request, pk):
    record = get_object_or_404(Attendance.objects.select_related("employee"), pk=pk)
    form = AttendanceCorrectionForm(
        request.POST or None, employee=record.employee, instance=record,
        initial={"note": ""},
    )
    back = f'{reverse("hrd:attendance_employee", args=[record.employee_id])}?month={record.work_date:%Y-%m}'
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Record corrected.")
        return redirect(back)
    return render(request, "hrd/form.html", {
        "form": form, "title": f"Correct {record.employee.full_name}, {record.work_date}", "cancel_url": back,
    })



# ---- Payslips -------------------------------------------------------------

@login_required
@permission_required("hrd.view_all_payslips", raise_exception=True)
def payslip_list(request):
    first = parse_month(request.GET.get("month"), timezone.localdate().replace(day=1))
    all_drafts = request.GET.get("status") == "draft"  # from the dashboard: drafts of every month, also forgotten ones
    slips = Payslip.objects.select_related("employee__department")
    slips = slips.filter(status=Payslip.Status.DRAFT) if all_drafts else slips.filter(month=first)
    _last, next_first, previous_first = month_bounds(first)
    return render(request, "hrd/payslip_list.html", {
        "slips": slips, "all_drafts": all_drafts, "month": first, "previous_month": previous_first, "next_month": next_first,
        "total_net": sum((s.net for s in slips), 0),
        "drafts": sum(s.status == Payslip.Status.DRAFT for s in slips),
    })


def _payslip_attendance(employee_id, month):
    """What the attendance box beside the payslip form shows. Information only: it never changes the figures."""
    employee = None
    if whole_number(employee_id):
        employee = Employee.objects.filter(pk=employee_id).first()
    if employee is None or month is None:
        return {"employee": None}
    return {"employee": employee, "month": month, **month_summary(employee, month)}


@login_required
@permission_required("hrd.view_all_attendance", raise_exception=True)
def payslip_attendance(request):
    """Returns just the attendance box (used by HTMX when HR picks another employee or month)."""
    return render(request, "hrd/_payslip_attendance.html", {
        "attendance": _payslip_attendance(request.GET.get("employee"), parse_month(request.GET.get("month"), None)),
    })


@login_required
@permission_required("hrd.add_payslip", raise_exception=True)
def payslip_create(request):
    first = parse_month(request.GET.get("month"), timezone.localdate().replace(day=1))
    form = PayslipForm(request.POST or None, initial={"month": first})
    back = f'{reverse("hrd:payslip_list")}?month={first:%Y-%m}'
    if request.method == "POST" and form.is_valid():
        slip = form.save()
        messages.success(request, f"Draft payslip saved for {slip.employee.full_name}.")
        return redirect(f'{reverse("hrd:payslip_list")}?month={slip.month:%Y-%m}')
    return render(request, "hrd/payslip_form.html", {
        "form": form, "title": "New payslip", "cancel_url": back,
        "attendance": _payslip_attendance(
            request.POST.get("employee"), parse_month(request.POST.get("month"), first),
        ),
    })


@login_required
@permission_required("hrd.change_payslip", raise_exception=True)
@transaction.atomic
def payslip_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    slip = get_object_or_404(Payslip.objects.select_for_update(of=("self",)).select_related("employee"), pk=pk)
    if slip.status != Payslip.Status.DRAFT:
        messages.error(request, "A published payslip cannot be edited. Send it back to draft first.")
        return redirect("hrd:payslip_detail", pk=slip.pk)
    form = PayslipForm(request.POST or None, instance=slip)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Payslip saved.")
        return redirect("hrd:payslip_detail", pk=slip.pk)
    return render(request, "hrd/payslip_form.html", {
        "form": form, "title": f"Edit payslip: {slip.employee.full_name}, {slip.month:%B %Y}",
        "cancel_url": reverse("hrd:payslip_detail", args=[slip.pk]),
        "attendance": _payslip_attendance(slip.employee_id, slip.month),
    })


@login_required
def payslip_detail(request, pk):
    slip = get_object_or_404(Payslip.objects.select_related("employee__department", "employee__position"), pk=pk)
    if not can_see_payslip(request.user, slip):
        raise Http404  # someone else's payslip looks the same as one that does not exist
    return render(request, "hrd/payslip_detail.html", {"slip": slip})


@login_required
def my_payslips(request):
    employee = current_employee(request.user)
    slips = []
    if employee:
        slips = employee.payslips.filter(status=Payslip.Status.PUBLISHED)
    return render(request, "hrd/my_payslips.html", {"employee": employee, "slips": slips})


def _payslip_action(request, pk, permission, action, done_message, then="hrd:payslip_detail"):
    if not request.user.has_perm(permission):
        raise PermissionDenied
    slip = get_object_or_404(Payslip, pk=pk)
    try:
        action(slip.pk)
        messages.success(request, done_message)
    except PayslipRefused as problem:
        messages.error(request, str(problem))
        return redirect("hrd:payslip_detail", pk=slip.pk)
    if then == "hrd:payslip_list":
        return redirect(f'{reverse("hrd:payslip_list")}?month={slip.month:%Y-%m}')
    return redirect(then, pk=slip.pk)


@login_required
@require_POST
def payslip_publish(request, pk):
    return _payslip_action(request, pk, "hrd.change_payslip", publish_payslip, "Published. The employee can see it now.")


@login_required
@require_POST
def payslip_unpublish(request, pk):
    return _payslip_action(request, pk, "hrd.change_payslip", unpublish_payslip, "Sent back to draft. The employee can no longer see it.")


@login_required
@require_POST
def payslip_delete(request, pk):
    return _payslip_action(request, pk, "hrd.delete_payslip", delete_payslip, "Draft deleted.", then="hrd:payslip_list")


# ---- Recruitment ----------------------------------------------------------

@login_required
@permission_required("hrd.view_jobopening", raise_exception=True)
def opening_list(request):
    openings = JobOpening.objects.select_related("position__department")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        openings = openings.filter(
            Q(position__title__icontains=q) | Q(position__department__name__icontains=q)
        )
    if status in JobOpening.Status.values:
        openings = openings.filter(status=status)
    # pk last: two openings from the same day for the same title still have a fixed order.
    page = paginate(request, openings.order_by("-opened_on", "position__title", "pk"))
    return render(request, "hrd/opening_list.html", {
        "openings": page, "page": page, "filters": keep_filters(request),
        "q": q, "status": status, "statuses": JobOpening.Status.choices,
    })


@login_required
@permission_required("hrd.add_jobopening", raise_exception=True)
def opening_create(request):
    form = JobOpeningForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Job opening created.")
        return redirect("hrd:opening_list")
    return render(request, "hrd/form.html", {
        "form": form, "title": "New job opening", "cancel_url": reverse("hrd:opening_list"),
    })


@login_required
@permission_required("hrd.change_jobopening", raise_exception=True)
@transaction.atomic
def opening_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    opening = get_object_or_404(JobOpening.objects.select_for_update(of=("self",)).select_related("position"), pk=pk)
    title = f"Edit opening: {opening.position.title}"
    form = JobOpeningForm(request.POST or None, instance=opening)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Job opening updated.")
        return redirect("hrd:opening_list")
    return render(request, "hrd/form.html", {
        "form": form, "title": title, "cancel_url": reverse("hrd:opening_list"),
    })


@login_required
@permission_required("hrd.view_jobopening", raise_exception=True)
def opening_detail(request, pk):
    opening = get_object_or_404(JobOpening.objects.select_related("position__department"), pk=pk)
    context = {"opening": opening}
    # Candidates are private: without the key they are not even loaded, so the page can't leak them.
    if request.user.has_perm("hrd.view_candidate"):
        everyone = list(opening.candidates.select_related("employee"))
        stage = request.GET.get("stage", "")
        order = Candidate.Stage.values
        shown = [c for c in everyone if c.stage == stage] if stage in order else everyone
        page = paginate(request, sorted(shown, key=lambda c: order.index(c.stage)))
        for candidate in page:
            candidate.moves = [] if candidate.employee_id else STAGE_MOVES[candidate.stage]
        context.update({
            "candidates": page, "page": page, "filters": keep_filters(request), "stage": stage,
            "total": len(everyone),
            "stages": [(value, label, sum(c.stage == value for c in everyone)) for value, label in Candidate.Stage.choices],
        })
    return render(request, "hrd/opening_detail.html", context)


@login_required
@permission_required("hrd.view_candidate", raise_exception=True)
def candidate_detail(request, pk):
    candidate = get_object_or_404(Candidate.objects.select_related("opening__position", "employee"), pk=pk)
    return render(request, "hrd/candidate_detail.html", {"candidate": candidate})


def _candidate_form(request, candidate, title, done_message):
    back = reverse("hrd:opening_detail", args=[candidate.opening_id])
    form = CandidateForm(request.POST or None, instance=candidate)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, done_message)
        return redirect(back)
    return render(request, "hrd/form.html", {"form": form, "title": title, "cancel_url": back})


@login_required
@permission_required("hrd.add_candidate", raise_exception=True)
def candidate_create(request, pk):
    opening = get_object_or_404(JobOpening.objects.select_related("position"), pk=pk)
    if opening.status == JobOpening.Status.CLOSED:
        messages.error(request, "This opening is closed. Reopen it first.")
        return redirect("hrd:opening_detail", pk=opening.pk)
    return _candidate_form(
        request, Candidate(opening=opening), f"Add candidate: {opening.position.title}", "Candidate added.",
    )


@login_required
@permission_required("hrd.change_candidate", raise_exception=True)
@transaction.atomic
def candidate_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    candidate = get_object_or_404(Candidate.objects.select_for_update(of=("self",)).select_related("opening"), pk=pk)
    return _candidate_form(request, candidate, f"Edit candidate: {candidate.full_name}", "Candidate updated.")


@login_required
@permission_required("hrd.change_candidate", raise_exception=True)
@require_POST
def candidate_move(request, pk):
    candidate = get_object_or_404(Candidate, pk=pk)
    try:
        moved = move_candidate(candidate.pk, request.POST.get("stage", ""))
        messages.success(request, f"{moved.full_name}: {moved.get_stage_display()}.")
    except CandidateRefused as problem:
        messages.error(request, str(problem))
    return redirect("hrd:opening_detail", pk=candidate.opening_id)
