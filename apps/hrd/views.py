from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import DepartmentForm, PositionForm
from .models import Department, Position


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