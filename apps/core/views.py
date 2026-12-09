from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.core.paginator import Paginator
from .forms import CompanyProfileForm, UserCreateForm, UserEditForm
from .models import AuditLog, CompanyProfile


def manage_users_required(view):
    """Reusable lock: logged in AND holding the manage_users key."""
    return login_required(
        permission_required("core.manage_users", raise_exception=True)(view)
    )


@login_required
def dashboard(request):
    return render(request, "core/dashboard.html")


@login_required
@permission_required("core.access_hrd", raise_exception=True)
def hrd_home(request):
    return render(request, "core/placeholder.html", {"title": "HRD"})


@manage_users_required
def company_settings(request):
    company = CompanyProfile.load()
    form = CompanyProfileForm(request.POST or None, instance=company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Company settings saved.")
        return redirect("core:company_settings")
    return render(request, "core/company_settings.html", {"form": form})


@manage_users_required
def user_list(request):
    users = User.objects.prefetch_related("groups").order_by("username")
    return render(request, "core/user_list.html", {"users": users})


@manage_users_required
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "User created.")
        return redirect("core:user_list")
    return render(request, "core/user_form.html", {"form": form, "title": "Add user"})


@manage_users_required
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    form = UserEditForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "User updated.")
        return redirect("core:user_list")
    return render(
        request,
        "core/user_form.html",
        {"form": form, "title": f"Edit {user.username}"},
    )
@manage_users_required
def audit_list(request):
    paginator = Paginator(AuditLog.objects.select_related("user"), 50)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "core/audit_list.html", {"page": page})