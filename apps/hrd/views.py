from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import DepartmentForm
from .models import Department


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