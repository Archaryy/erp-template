import os

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.contrib.contenttypes.models import ContentType
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from .forms import CompanyProfileForm, ExtraAccessForm, RoleCreateForm, RoleNameForm, UserCreateForm, UserEditForm
from . import access, attachments, attention, branding, demo, modules, passwords, role_keys, roles
from .models import Attachment, AuditLog, CompanyProfile, ExtraAccess
from django.utils import timezone
from django.views.decorators.http import require_POST
from apps.core.notifications import mark_read
from apps.core.pagination import keep_filters, paginate
from apps.core.params import whole_number

def manage_users_required(view):
    """Reusable lock: logged in AND holding the manage_users key."""
    return login_required(
        permission_required("core.manage_users", raise_exception=True)(view)
    )


@login_required
def dashboard(request):
    on = modules.switches()  # a switched-off module gets no card and costs no queries
    # Where each card leads: the first page of the module this person may open. No page, no card.
    context = {"cards": role_keys.first_pages(request.user, on)}
    if on["hrd"] and request.user.has_perm("hrd.view_employee"):
        # Imported here so the core app doesn't depend on HRD at load time.
        from apps.hrd.models import Employee, LeaveRequest

        today = timezone.localdate()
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
        # Names of people on approved leave today (first five, plus a "+ n more" count).
        out_today = list(
            LeaveRequest.objects.filter(
                status=LeaveRequest.Status.APPROVED,
                start_date__lte=today,
                end_date__gte=today,
            ).select_related("employee")
        )
        if request.user.has_perm("hrd.view_all_attendance"):
            from apps.hrd.models import Attendance

            context["hrd_stats"]["in_today"] = Attendance.objects.filter(work_date=today).count()
        if request.user.has_perm("hrd.approve_leaverequest"):
            waiting = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING)
            if not CompanyProfile.load().allow_self_approval:
                waiting = waiting.exclude(employee__user=request.user)  # the same requests as the Approvals page
            context["hrd_stats"]["to_approve"] = waiting.count()
        if request.user.has_perm("hrd.change_payslip"):  # the key that publishes
            from apps.hrd.models import Payslip

            context["hrd_stats"]["draft_payslips"] = Payslip.objects.filter(status=Payslip.Status.DRAFT).count()
        context["hrd_stats"]["out_names"] = [l.employee.full_name for l in out_today[:5]]
        context["hrd_stats"]["out_more"] = max(len(out_today) - 5, 0)
    if on["sales"] and request.user.has_perm("sales.view_customer"):
        from apps.sales.models import Customer
        from apps.sales.rules import visible_customers

        customers = visible_customers(request.user)
        context["sales_stats"] = {
            "active": customers.filter(status=Customer.Status.ACTIVE).count(),
            "prospects": customers.filter(status=Customer.Status.PROSPECT).count(),
            "all": request.user.has_perm("sales.view_all_customer"),
        }
    if on["sales"] and request.user.has_perm("sales.view_opportunity"):
        from django.db.models import Sum

        from apps.sales.models import Opportunity
        from apps.sales.rules import visible_opportunities

        open_deals = visible_opportunities(request.user).exclude(
            stage__in=[Opportunity.Stage.WON, Opportunity.Stage.LOST]
        )
        # setdefault: a role may see deals without being allowed to see customers.
        sales = context.setdefault("sales_stats", {})
        sales["open_deals"] = open_deals.count()
        sales["pipeline"] = open_deals.aggregate(total=Sum("expected_value"))["total"] or 0

        # One row per open stage, with a bar width relative to the biggest stage.
        per_stage = {
            row["stage"]: row
            for row in open_deals.order_by().values("stage").annotate(n=Count("id"), value=Sum("expected_value"))
        }
        stages = []
        for stage in (Opportunity.Stage.QUALIFICATION, Opportunity.Stage.PROPOSAL, Opportunity.Stage.NEGOTIATION):
            row = per_stage.get(stage.value, {})
            stages.append({"label": stage.label, "count": row.get("n", 0), "value": row.get("value") or 0})
        biggest = max((s["value"] for s in stages), default=0)
        for s in stages:
            s["pct"] = round(s["value"] * 100 / biggest) if biggest else 0
        sales["stages"] = stages
    if on["sales"] and request.user.has_perm("sales.view_quote"):
        from apps.sales.models import Quote
        from apps.sales.rules import visible_quotes

        sales = context.setdefault("sales_stats", {})
        sales["quotes_waiting"] = visible_quotes(request.user).filter(status=Quote.Status.SENT).count()
    if on["sales"] and request.user.has_perm("sales.view_invoice"):
        from django.db.models import Sum

        from apps.sales.models import Invoice, Payment
        from apps.sales.rules import visible_invoices

        def still_owed(invoices):
            billed = invoices.aggregate(total=Sum("total"))["total"] or 0
            paid = Payment.objects.filter(invoice__in=invoices).aggregate(total=Sum("amount"))["total"] or 0
            return billed - paid

        unpaid = visible_invoices(request.user).filter(
            status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTLY_PAID]
        )
        overdue = unpaid.filter(due_date__lt=timezone.localdate())
        sales = context.setdefault("sales_stats", {})
        sales["invoices"] = {
            "unpaid_count": unpaid.count(),
            "unpaid": still_owed(unpaid),
            "overdue_count": overdue.count(),
            "overdue": still_owed(overdue),
        }
    if on["marketing"] and request.user.has_perm("marketing.view_campaign"):
        from datetime import timedelta

        from apps.marketing.models import Campaign, ContentItem
        from apps.sales.models import Lead

        month_start = timezone.localdate().replace(day=1)
        due_soon = ContentItem.objects.filter(
            publish_date__gte=timezone.localdate(),
            publish_date__lt=timezone.localdate() + timedelta(days=7),
        ).exclude(status=ContentItem.Status.PUBLISHED).order_by("publish_date", "title")

        context["marketing_stats"] = {
            # A count only (no names), so it is safe for roles that can't open Sales.
            "leads_this_month": Lead.objects.filter(
                campaign__isnull=False, created_at__date__gte=month_start
            ).count(),
            "due_items": list(due_soon[:5]),
            "active_campaigns": Campaign.objects.filter(status=Campaign.Status.ACTIVE).count(),
            "content_this_week": ContentItem.objects.filter(
                publish_date__gte=timezone.localdate(),
                publish_date__lt=timezone.localdate() + timedelta(days=7),
            ).exclude(status=ContentItem.Status.PUBLISHED).count(),
        }
    if on["stock"] and request.user.has_perm("stock.view_stockitem"):
        from apps.stock.levels import low, with_levels

        items = with_levels()
        context["stock_stats"] = {
            "items": items.count(),
            "low": low(items).count(),
        }
        if request.user.has_perm("sales.view_order") and request.user.has_perm("sales.add_delivery"):
            from apps.sales.models import Order
            from apps.sales.rules import visible_orders

            context["stock_stats"]["to_deliver"] = visible_orders(request.user).filter(status__in=Order.WAITING).count()
    if on["purchasing"] and request.user.has_perm("purchasing.view_purchaseorder"):
        from apps.purchasing.models import PurchaseOrder

        waiting = PurchaseOrder.objects.filter(status__in=PurchaseOrder.WAITING)
        context["purchasing_stats"] = {
            "waiting": waiting.count(),
            "late": waiting.filter(expected_date__lt=timezone.localdate()).count(),
        }
    if on["accounting"] and request.user.has_perm("accounting.view_expense"):
        from apps.accounting.models import Expense, still_owed as expenses_owed

        to_pay = Expense.objects.filter(status__in=Expense.OPEN)
        context["accounting_stats"] = {
            "unpaid": to_pay.count(),
            "owed": expenses_owed(to_pay),
            "overdue": to_pay.filter(due_date__lt=timezone.localdate()).count(),
        }
    context["todo"] = attention.todo(context)
    return render(request, "core/dashboard.html", context)

@require_POST
def demo_login(request):
    """A button on the login page of a public demo. Everywhere else this page does not exist."""
    if not demo.is_on():
        raise Http404
    user = demo.user_for(request.POST.get("username", ""))
    if user is None:
        raise Http404
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("core:dashboard")


@login_required
def start(request):
    """Where the login page sends you. An admin of a brand-new install goes to the setup wizard first."""
    if request.user.has_perm("core.manage_users") and not CompanyProfile.load().setup_done:
        return redirect("core:setup")
    return redirect("core:dashboard")


# The setup wizard: one screen per step, each saving part of Company settings.
SETUP_STEPS = [
    ("Your company", ["name", "currency", "timezone", "fiscal_year_start_month"]),
    ("Look", ["logo", "brand_colour"]),
    ("Modules", ["modules_on"]),
    ("Ready", []),
]


@manage_users_required
def setup(request):
    step = whole_number(request.GET.get("step")) or 1
    if step > len(SETUP_STEPS):
        step = 1
    title, fields = SETUP_STEPS[step - 1]
    company = CompanyProfile.load()
    if not fields:  # the last step: a checklist and the Finish button
        if request.method == "POST":
            company.setup_done = True
            company.save()
            messages.success(request, "Setup finished. You can change any of it later under Settings.")
            return redirect("core:dashboard")
        return render(request, "core/setup.html", {
            "step": step, "steps": SETUP_STEPS, "title": title,
            "roles_exist": Group.objects.exists(),
            "other_users": User.objects.exclude(pk=request.user.pk).count(),
        })
    form = CompanyProfileForm(request.POST or None, request.FILES or None, instance=company, only=fields)
    if request.method == "POST" and form.is_valid():
        branding.save_settings(form)
        return redirect(f"{reverse('core:setup')}?step={step + 1}")
    return render(request, "core/setup.html", {"step": step, "steps": SETUP_STEPS, "title": title, "form": form})


@manage_users_required
def company_settings(request):
    company = CompanyProfile.load()
    form = CompanyProfileForm(request.POST or None, request.FILES or None, instance=company)
    if request.method == "POST" and form.is_valid():
        branding.save_settings(form)
        messages.success(request, "Company settings saved.")
        return redirect("core:company_settings")
    return render(request, "core/company_settings.html", {"form": form})


def company_logo(request, name):
    """The logo, for anyone (the login page shows it too). Nothing secret: it is the company's public face.
    Only the current logo's name works, so an old link never shows a newer file."""
    company = CompanyProfile.load()
    if not company.logo or name != company.logo_filename:
        raise Http404
    extension = os.path.splitext(company.logo.name)[1].lower()
    try:
        response = FileResponse(company.logo.open("rb"), content_type=branding.LOGO_TYPES.get(extension, "application/octet-stream"))
    except FileNotFoundError:
        raise Http404
    # The name changes on every upload and pages link to it by name, so browsers may keep it a day.
    response["Cache-Control"] = "public, max-age=86400"
    return response


@manage_users_required
def user_list(request):
    users = User.objects.select_related("employee").prefetch_related("groups").order_by("username")
    q = request.GET.get("q", "").strip()
    if q:
        users = users.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q)
            | Q(last_name__icontains=q) | Q(email__icontains=q)
        )
    page = paginate(request, users)
    extra = {}  # user -> the last day of what they may do on top of their role today
    for user_id, last_day in access.counting_now().filter(user__in=[u.pk for u in page]).values_list("user", "ends_on"):
        extra[user_id] = max(last_day, extra.get(user_id, last_day))
    for user in page:
        user.extra_until = extra.get(user.pk)
    return render(request, "core/user_list.html", {
        "users": page, "page": page, "filters": keep_filters(request), "q": q,
    })


@manage_users_required
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        if form.cleaned_data["temporary"]:
            passwords.require_new_password(user, by=request.user)
        messages.success(request, "User created.")
        return redirect("core:user_list")
    return render(request, "core/user_form.html", {"form": form, "title": "Add user"})


@manage_users_required
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    form = UserEditForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        if form.cleaned_data["temporary"]:
            passwords.require_new_password(user, by=request.user)
        else:
            passwords.clear(user)
        messages.success(request, "User updated.")
        return redirect("core:user_list")
    return render(
        request,
        "core/user_form.html",
        {
            "form": form, "title": f"Edit {user.username}", "person": user,
            "extra_access": [
                {
                    "it": extra, "open": extra.stopped_at is None and extra.ends_on >= timezone.localdate(),
                    "may": sorted(
                        role_keys.LABELS[key] for key in
                        (f"{p.content_type.app_label}.{p.codename}" for p in extra.permissions.all()) if key in role_keys.LABELS
                    ),
                }
                for extra in user.extra_access.select_related("given_by", "stopped_by").prefetch_related("permissions__content_type")[:10]
            ],
        },
    )


@manage_users_required
def access_give(request, pk):
    """Something extra for one person, for a while."""
    user = get_object_or_404(User, pk=pk)
    form = ExtraAccessForm(request.POST or None)
    ticked, reasons = set(request.POST.getlist("keys")), []
    if request.method == "GET":  # start with the boxes of the role this person stands in for
        like = Group.objects.filter(pk=whole_number(request.GET.get("role"))).first()
        ticked = roles.keys_of(like) if like else set()
    elif form.is_valid():
        try:
            access.give(user.pk, ticked, by=request.user, confirmed=request.POST.getlist("confirm"), **form.cleaned_data)
        except roles.NeedsConfirming as question:
            reasons = question.reasons
        except roles.RoleRefused as problem:
            form.add_error(None, str(problem))
        else:
            messages.success(request, f"Extra access given to {user.username}. It stops by itself after the last day.")
            return redirect("core:user_edit", user.pk)
    return render(request, "core/access_give.html", {
        "person": user, "form": form, "reasons": reasons, "roles": Group.objects.order_by("name"),
        "like": whole_number(request.GET.get("role")),
        "sections": _sections(ticked, has=User.objects.get(pk=user.pk).get_all_permissions(), without=("admin",)),
    })


@manage_users_required
@require_POST
def access_stop(request, pk):
    extra = get_object_or_404(ExtraAccess, pk=pk)
    try:
        access.stop(extra.pk, by=request.user)
        messages.success(request, f"The extra access of {extra.user.username} has ended.")
    except roles.RoleRefused as problem:
        messages.error(request, str(problem))
    return redirect("core:user_edit", extra.user_id)


def _sections(ticked, has=(), without=()):
    """The boxes of role_keys.ROWS for _role_boxes.html. What is in `has` is shown ticked and fixed."""
    on = modules.switches()
    return [
        {
            "label": modules.MODULES[module].label if module in modules.MODULES else "Administration",
            "off": not on.get(module, True),
            "rows": [
                {"label": row.label, "serious": bool(row.warning),
                 "boxes": [{"key": key, "word": word, "on": key in ticked or key in has, "fixed": key in has} for key, word in row.keys]}
                for row in rows
            ],
        }
        for module, rows in role_keys.ROWS.items() if module not in without
    ]




@manage_users_required
def role_list(request):
    on = modules.switches()
    rows = []
    for role in Group.objects.annotate(people=Count("user")).order_by("name"):
        keys = roles.keys_of(role)
        built_in = roles.is_built_in(role)
        rows.append({
            "role": role, "own": not built_in, "changed": built_in and any(roles.differs(role, keys)),
            "admin": "core.manage_users" in keys, "pay": "hrd.view_all_payslips" in keys,
            "modules": [m.label for key, m in modules.MODULES.items() if on[key] and role_keys.access_key(key) in keys],
        })
    return render(request, "core/role_list.html", {"rows": rows})


@manage_users_required
def role_create(request):
    form = RoleCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        role = roles.create_role(form.cleaned_data["name"], form.cleaned_data["copy_from"])
        messages.success(request, f"Role {role.name} created. Now tick what it may do.")
        return redirect("core:role_edit", role.pk)
    return render(request, "core/role_create.html", {"form": form, "cancel_url": reverse("core:role_list")})


@manage_users_required
def role_edit(request, pk):
    role = get_object_or_404(Group, pk=pk)
    built_in = roles.is_built_in(role)
    now = roles.keys_of(role)
    ticked, seen, reasons = now, roles.version(now), []
    if request.method == "POST":
        ticked, seen = set(request.POST.getlist("keys")), request.POST.get("seen", "")
        try:
            added = roles.save_role(role.pk, ticked, by=request.user, seen=seen, confirmed=request.POST.getlist("confirm"))
        except roles.NeedsConfirming as question:
            reasons = question.reasons
        except roles.RoleRefused as problem:
            messages.error(request, str(problem))
            return redirect("core:role_edit", role.pk)
        else:
            messages.success(request, f"Role {role.name} saved. It counts from the next click of everyone who has it.")
            if added:
                messages.success(request, "Also ticked, because the rest needs it: " + ", ".join(sorted(role_keys.LABELS[key] for key in added)) + ".")
            return redirect("core:role_edit", role.pk)
    extra, missing = roles.differs(role, now) if built_in else ((), ())
    people = role.user_set.order_by("username")
    return render(request, "core/role_edit.html", {
        "role": role, "built_in": built_in, "seen": seen, "reasons": reasons,
        "extra": sorted(role_keys.LABELS[key] for key in extra), "missing": sorted(role_keys.LABELS[key] for key in missing),
        "people": people[:10], "people_count": people.count(),
        "name_form": None if built_in else RoleNameForm(role=role),
        "sections": _sections(ticked),
    })


@manage_users_required
@require_POST
def role_rename(request, pk):
    role = get_object_or_404(Group, pk=pk)
    form = RoleNameForm(request.POST, role=role)
    if form.is_valid():
        _role_action(request, lambda: roles.rename_role(pk, form.cleaned_data["name"]), "Renamed to {}.")
    else:
        messages.error(request, " ".join(form.errors["name"]))
    return redirect("core:role_edit", pk)


@manage_users_required
@require_POST
def role_reset(request, pk):
    get_object_or_404(Group, pk=pk)
    _role_action(request, lambda: roles.reset_role(pk, by=request.user), "Role {} is back to the standard.")
    return redirect("core:role_edit", pk)


@manage_users_required
@require_POST
def role_delete(request, pk):
    get_object_or_404(Group, pk=pk)
    if _role_action(request, lambda: roles.delete_role(pk), "Role {} deleted."):
        return redirect("core:role_list")
    return redirect("core:role_edit", pk)


def _role_action(request, action, done_message):
    try:
        role = action()
    except roles.RoleRefused as problem:
        messages.error(request, str(problem))
        return False
    messages.success(request, done_message.format(role.name))
    return True


@manage_users_required
def audit_list(request):
    logs = AuditLog.objects.select_related("user")
    q = request.GET.get("q", "").strip()
    action = request.GET.get("action", "")
    model = request.GET.get("model", "")
    if q:
        logs = logs.filter(Q(object_repr__icontains=q) | Q(user__username__icontains=q))
    if action in dict(AuditLog.ACTION_CHOICES):
        logs = logs.filter(action=action)
    if model:
        logs = logs.filter(model_name=model)  # an unknown name simply matches nothing
    model_names = AuditLog.objects.order_by().values_list("model_name", flat=True).distinct().order_by("model_name")
    page = paginate(request, logs, per_page=50)
    return render(request, "core/audit_list.html", {
        "page": page, "filters": keep_filters(request),
        "q": q, "action": action, "model": model,
        "actions": AuditLog.ACTION_CHOICES, "model_names": model_names,
    })


@login_required
def notification_list(request):
    page = paginate(request, request.user.notifications.all())
    return render(request, "core/notification_list.html", {
        "notifications": page, "page": page, "filters": keep_filters(request),
    })


@login_required
@require_POST
def notification_open(request, pk):
    """Mark one message as read, then go to the page it is about."""
    mine = request.user.notifications.filter(pk=pk)  # someone else's message is a 404
    notification = get_object_or_404(mine)
    mark_read(mine)
    return redirect(notification.url or "core:notification_list")


@login_required
@require_POST
def notification_read_all(request):
    mark_read(request.user.notifications.all())
    return redirect("core:notification_list")


def _record(content_type, object_id):
    model = content_type.model_class()
    if model is None or attachments.rule_for(model) is None:
        raise Http404
    modules.require(model._meta.app_label)  # files of a switched-off module are hidden too
    return get_object_or_404(model, pk=object_id)


def _visible_attachment(request, pk):
    """The attachment, if you may see the record it belongs to. Otherwise a 404, as if it did not exist."""
    attachment = get_object_or_404(Attachment.objects.select_related("content_type"), pk=pk)
    record = _record(attachment.content_type, attachment.object_id)
    if not attachments.can_view(request.user, record):
        raise Http404
    return attachment, record


@login_required
@require_POST
def attachment_add(request, content_type_id, object_id):
    record = _record(get_object_or_404(ContentType, pk=content_type_id), object_id)
    if not attachments.can_view(request.user, record):
        raise Http404
    if not attachments.can_change(request.user, record):
        raise PermissionDenied
    upload = request.FILES.get("file")
    if upload is None:
        messages.error(request, "Choose a file first.")
    else:
        try:
            attachments.add_attachment(record, upload, request.user)
            messages.success(request, f"Attached {upload.name}.")
        except attachments.AttachmentRefused as problem:
            messages.error(request, str(problem))
    return redirect(attachments.back_url(record))


@login_required
def attachment_download(request, pk):
    attachment, _record_ = _visible_attachment(request, pk)
    try:
        handle = attachment.file.open("rb")
    except FileNotFoundError:
        raise Http404
    # Always a download, never shown in the browser: a file can't run as a web page this way.
    return FileResponse(handle, as_attachment=True, filename=attachment.original_name)


@login_required
@require_POST
def attachment_delete(request, pk):
    attachment, record = _visible_attachment(request, pk)
    if not attachments.can_change(request.user, record):
        raise PermissionDenied
    attachments.delete_attachment(attachment)
    messages.success(request, f"Deleted {attachment.original_name}.")
    return redirect(attachments.back_url(record))


@login_required
def csv_import(request, key):
    """Step 1: upload. Step 2: preview with errors per line. Step 3: confirm, and every row is saved or none."""
    from django.db import transaction
    from django.urls import reverse

    from . import csv_tools

    importer = csv_tools.importer_for(key)
    if importer is None:
        raise Http404
    modules.require(importer.permission.split(".")[0])  # "hrd.add_employee" belongs to HRD
    if not request.user.has_perm(importer.permission):
        raise PermissionDenied
    if request.GET.get("template"):
        return csv_tools.template(importer)
    session_key = f"csv_import_{key}"
    context = {"importer": importer, "back_url": reverse(importer.back_url_name), "noun": key.rstrip("s")}
    if request.method != "POST":
        return render(request, "core/csv_import.html", context)

    confirming = "confirm" in request.POST
    source = request.session.get(session_key) if confirming else request.FILES.get("file")
    if source is None:
        context["problem"] = "Choose a CSV file first." if not confirming else "That preview expired. Upload the file again."
        return render(request, "core/csv_import.html", context)
    try:
        text, rows = csv_tools.read(source, importer)
    except csv_tools.CsvRefused as problem:
        context["problem"] = str(problem)
        return render(request, "core/csv_import.html", context)
    checked = csv_tools.check(rows, importer, request.user)
    bad = sum(1 for *_rest, errors in checked if errors)
    if confirming and not bad:  # checked again: the database may have changed since the preview
        with transaction.atomic():
            for _number, _row, form, _errors in checked:
                importer.save(form, request.user)
        request.session.pop(session_key, None)
        messages.success(request, f"Imported {len(checked)} row{'s' if len(checked) != 1 else ''}.")
        return redirect(importer.back_url_name)
    request.session[session_key] = text  # kept until Import is pressed; never saved as records before that
    columns = importer.preview_columns()
    context.update({
        "checked": checked, "bad": bad, "columns": columns,
        "lines": [{"number": n, "values": [row.get(c, "") for c in columns], "errors": errors} for n, row, _f, errors in checked],
    })
    return render(request, "core/csv_import.html", context)
