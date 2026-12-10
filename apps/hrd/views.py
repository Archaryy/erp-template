from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .forms import DepartmentForm, EmployeeForm, PositionForm
from .models import Department, Employee, Position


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
    if dept.isdigit():
        employees = employees.filter(department_id=dept)
    if status in Employee.Status.values:
        employees = employees.filter(status=status)
    return render(request, "hrd/employee_list.html", {
        "employees": employees,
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
        Employee.objects.select_related("department", "position", "manager"), pk=pk
    )
    return render(request, "hrd/employee_detail.html", {"employee": employee})


@login_required
@permission_required("hrd.add_employee", raise_exception=True)
def employee_create(request):
    form = EmployeeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        employee = form.save()
        messages.success(request, "Employee created.")
        return redirect("hrd:employee_detail", pk=employee.pk)
    return render(request, "hrd/form.html", {
        "form": form,
        "title": "Add employee",
        "cancel_url": reverse("hrd:employee_list"),
    })


@login_required
@permission_required("hrd.change_employee", raise_exception=True)
def employee_edit(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeForm(request.POST or None, instance=employee)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Employee updated.")
        return redirect("hrd:employee_detail", pk=employee.pk)
    return render(request, "hrd/form.html", {
        "form": form,
        "title": f"Edit {employee.full_name}",
        "cancel_url": reverse("hrd:employee_detail", args=[employee.pk]),
    })