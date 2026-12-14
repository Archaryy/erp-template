from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.core.paginator import Paginator
from .forms import CompanyProfileForm, UserCreateForm, UserEditForm
from .models import AuditLog, CompanyProfile
from datetime import date

def manage_users_required(view):
    """Reusable lock: logged in AND holding the manage_users key."""
    return login_required(
        permission_required("core.manage_users", raise_exception=True)(view)
    )


@login_required
def dashboard(request):
    context = {}
    if request.user.has_perm("hrd.view_employee"):
        # Imported here so the core app doesn't depend on HRD at load time.
        from apps.hrd.models import Employee, LeaveRequest

        today = date.today()
        context["hrd_stats"] = {
            "employees": Employee.objects.exclude(
                status__in=[Employee.Status.RESIGNED, Employee.Status.TERMINATED]
            ).count(),
            "pending_leave": LeaveRequest.objects.filter(
                status=LeaveRequest.Status.PENDING
            ).count(),
            "on_leave_today": LeaveRequest.objects.filter(
                status=LeaveRequest.Status.APPROVED,
                start_date__lte=today,
                end_date__gte=today,
            ).count(),
        }
    if request.user.has_perm("sales.view_customer"):
        from apps.sales.models import Customer
        from apps.sales.rules import visible_customers

        customers = visible_customers(request.user)
        context["sales_stats"] = {
            "active": customers.filter(status=Customer.Status.ACTIVE).count(),
            "prospects": customers.filter(status=Customer.Status.PROSPECT).count(),
            "all": request.user.has_perm("sales.view_all_customer"),
        }
    if request.user.has_perm("sales.view_opportunity"):
        from django.db.models import Sum

        from apps.sales.models import Opportunity
        from apps.sales.rules import visible_opportunities

        open_deals = visible_opportunities(request.user).exclude(
            stage__in=[Opportunity.Stage.WON, Opportunity.Stage.LOST]
        )
        context["sales_stats"]["open_deals"] = open_deals.count()
        context["sales_stats"]["pipeline"] = (
            open_deals.aggregate(total=Sum("expected_value"))["total"] or 0
        )
    if request.user.has_perm("marketing.view_campaign"):
        from datetime import timedelta

        from apps.marketing.models import Campaign, ContentItem

        context["marketing_stats"] = {
            "active_campaigns": Campaign.objects.filter(status=Campaign.Status.ACTIVE).count(),
            "content_this_week": ContentItem.objects.filter(
                publish_date__gte=date.today(),
                publish_date__lt=date.today() + timedelta(days=7),
            ).exclude(status=ContentItem.Status.PUBLISHED).count(),
        }
    return render(request, "core/dashboard.html", context)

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
    users = User.objects.select_related("employee").prefetch_related("groups").order_by("username")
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