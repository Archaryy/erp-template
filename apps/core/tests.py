from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from .models import AuditLog, CompanyProfile


class CompanySettingsTests(TestCase):
    def setUp(self):
        self.url = reverse("core:company_settings")

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_user_without_key_gets_403(self):
        User.objects.create_user("emp", password="x")
        self.client.login(username="emp", password="x")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)

    def test_superuser_can_save(self):
        User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")
        response = self.client.post(self.url, {
            "name": "Acme",
            "currency": "IDR",
            "timezone": "Asia/Jakarta", "fiscal_year_start_month": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(CompanyProfile.load().name, "Acme")
class UserManagementTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password="x")
        self.group = Group.objects.create(name="HR Manager")

    def test_user_without_key_gets_403(self):
        User.objects.create_user("emp", password="x")
        self.client.login(username="emp", password="x")
        response = self.client.get(reverse("core:user_list"))
        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, "403.html")

    def test_admin_can_create_user_with_role(self):
        self.client.login(username="boss", password="x")
        response = self.client.post(reverse("core:user_create"), {
            "username": "hr1",
            "first_name": "Hana",
            "password1": "S3cure-pass-91",
            "password2": "S3cure-pass-91",
            "role": self.group.pk,
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="hr1")
        self.assertEqual(list(user.groups.all()), [self.group])

    def test_admin_can_change_role(self):
        user = User.objects.create_user("emp", password="x")
        self.client.login(username="boss", password="x")
        self.client.post(reverse("core:user_edit", args=[user.pk]), {
            "first_name": "",
            "last_name": "",
            "email": "",
            "is_active": "on",
            "role": self.group.pk,
        })
        self.assertEqual(list(user.groups.all()), [self.group])
class AuditLogTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")

    def test_creating_a_user_is_logged_with_the_actor(self):
        self.client.post(reverse("core:user_create"), {
            "username": "newbie",
            "password1": "S3cure-pass-91",
            "password2": "S3cure-pass-91",
        })
        log = AuditLog.objects.get(model_name="User", action="created", object_repr="newbie")
        self.assertEqual(log.user, self.boss)
        self.assertNotIn("pbkdf2", str(log.changes))  # password never stored

    def test_company_change_records_old_and_new(self):
        self.client.post(reverse("core:company_settings"), {
            "name": "Acme",
            "currency": "IDR",
            "timezone": "Asia/Jakarta", "fiscal_year_start_month": "1",
        })
        log = AuditLog.objects.filter(model_name="CompanyProfile", action="updated").first()
        self.assertEqual(log.changes["name"], ["My Company", "Acme"])

    def test_non_admin_cannot_see_audit_log(self):
        User.objects.create_user("emp", password="x")
        self.client.login(username="emp", password="x")
        response = self.client.get(reverse("core:audit_list"))
        self.assertEqual(response.status_code, 403)

# ---------------------------------------------------------------------------
# Paging: the helper functions, then the list pages that use them
# ---------------------------------------------------------------------------

from django.contrib.auth.models import Permission  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.sales.models import Customer, Invoice, Payment, Quote  # noqa: E402

from .pagination import PAGE_SIZE, keep_filters, paginate  # noqa: E402


class PaginationHelperTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        for i in range(60):
            User.objects.create_user(f"user{i:02}", password="x")
        self.users = User.objects.order_by("username")

    def page(self, query=""):
        return paginate(self.factory.get("/x/" + query), self.users, per_page=25)

    def test_no_page_in_the_address_gives_page_one(self):
        self.assertEqual(self.page().number, 1)

    def test_a_page_number_picks_that_page(self):
        page = self.page("?page=2")
        self.assertEqual(page.number, 2)
        self.assertEqual(page[0].username, "user25")

    def test_nonsense_gives_page_one_instead_of_crashing(self):
        self.assertEqual(self.page("?page=abc").number, 1)
        self.assertEqual(self.page("?page=").number, 1)

    def test_a_number_that_is_too_big_gives_the_last_page(self):
        self.assertEqual(self.page("?page=999").number, 3)

    def test_default_page_size_is_25(self):
        self.assertEqual(PAGE_SIZE, 25)
        self.assertEqual(len(paginate(self.factory.get("/x/"), self.users)), 25)

    def test_keep_filters_drops_only_the_page_number(self):
        request = self.factory.get("/x/?q=acme&status=new&page=3")
        self.assertEqual(keep_filters(request), "q=acme&status=new")

    def test_keep_filters_copes_with_no_page_and_with_nothing_at_all(self):
        self.assertEqual(keep_filters(self.factory.get("/x/?q=acme")), "q=acme")
        self.assertEqual(keep_filters(self.factory.get("/x/")), "")

    def test_keep_filters_does_not_change_the_real_request(self):
        request = self.factory.get("/x/?q=acme&page=3")
        keep_filters(request)
        self.assertEqual(request.GET["page"], "3")


class PagedListPageTests(TestCase):
    def setUp(self):
        self.rep1 = User.objects.create_user("rep1", password="x")
        self.rep2 = User.objects.create_user("rep2", password="x")
        view_customer = Permission.objects.get(content_type__app_label="sales", codename="view_customer")
        self.rep1.user_permissions.add(view_customer)
        self.rep2.user_permissions.add(view_customer)
        self.url = reverse("sales:customer_list")

    def make_customers(self, owner, count, prefix="Client"):
        Customer.objects.bulk_create(
            Customer(name=f"{prefix} {i:02}", owner=owner) for i in range(count)
        )

    def test_first_page_has_25_rows_and_says_where_you_are(self):
        self.make_customers(self.rep1, 30)
        self.client.login(username="rep1", password="x")
        response = self.client.get(self.url)
        self.assertEqual(len(response.context["page"]), 25)
        self.assertContains(response, "Showing 1&ndash;25 of 30")
        self.assertContains(response, "Page 1 of 2")

    def test_second_page_has_the_rest(self):
        self.make_customers(self.rep1, 30)
        self.client.login(username="rep1", password="x")
        response = self.client.get(self.url + "?page=2")
        self.assertEqual(len(response.context["page"]), 5)
        self.assertContains(response, "Page 2 of 2")

    def test_bad_page_numbers_do_not_crash(self):
        self.make_customers(self.rep1, 30)
        self.client.login(username="rep1", password="x")
        self.assertEqual(self.client.get(self.url + "?page=abc").context["page"].number, 1)
        self.assertEqual(self.client.get(self.url + "?page=999").context["page"].number, 2)

    def test_no_pager_when_everything_fits_on_one_page(self):
        self.make_customers(self.rep1, 5)
        self.client.login(username="rep1", password="x")
        self.assertNotContains(self.client.get(self.url), "Showing 1")

    def test_next_link_keeps_the_search(self):
        self.make_customers(self.rep1, 30, prefix="Acme")
        self.make_customers(self.rep1, 3, prefix="Other")
        self.client.login(username="rep1", password="x")
        response = self.client.get(self.url + "?q=Acme")
        self.assertContains(response, "of 30")  # the search narrowed it to the Acme ones
        self.assertContains(response, 'href="?q=Acme&amp;page=2"')

    def test_paging_never_reveals_someone_elses_rows(self):
        self.make_customers(self.rep2, 60, prefix="Secret")
        self.make_customers(self.rep1, 1, prefix="Mine")
        self.client.login(username="rep1", password="x")
        for query in ("", "?page=1", "?page=2", "?page=999"):
            response = self.client.get(self.url + query)
            self.assertContains(response, "Mine 00")
            self.assertNotContains(response, "Secret")
            self.assertNotContains(response, "Showing 1")  # one row: no pager, no hint of 60 more

    def test_user_list_is_paged_too(self):
        User.objects.create_superuser("boss", password="x")
        for i in range(30):
            User.objects.create_user(f"extra{i:02}", password="x")
        self.client.login(username="boss", password="x")
        self.assertEqual(len(self.client.get(reverse("core:user_list")).context["page"]), 25)


class AuditPagerTests(TestCase):
    """The audit log used to have an 'Older' link that went BACKWARDS."""

    def setUp(self):
        User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")
        self.url = reverse("core:audit_list")
        CompanyProfile.load()
        AuditLog.objects.all().delete()  # forget the rows created by making users
        AuditLog.objects.bulk_create(
            AuditLog(action="created", model_name="Thing", object_id=str(i), object_repr=f"Thing {i}")
            for i in range(120)
        )

    def test_next_link_goes_forward(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Page 1 of 3")
        self.assertContains(response, 'href="?page=2"')
        self.assertNotContains(response, "Previous")

    def test_middle_page_links_both_ways(self):
        response = self.client.get(self.url + "?page=2")
        self.assertContains(response, 'href="?page=1"')
        self.assertContains(response, 'href="?page=3"')

    def test_audit_log_shows_50_per_page(self):
        self.assertEqual(len(self.client.get(self.url).context["page"]), 50)


# ---------------------------------------------------------------------------
# Search and filters on the users list and the audit log
# ---------------------------------------------------------------------------

import warnings  # noqa: E402


class UserSearchTests(TestCase):
    def setUp(self):
        User.objects.create_superuser("boss", password="x")
        User.objects.create_user("alice", password="x", first_name="Alice", email="alice@example.com")
        User.objects.create_user("bob", password="x", first_name="Robert", email="rob@example.com")
        self.client.login(username="boss", password="x")
        self.url = reverse("core:user_list")

    def test_search_by_username(self):
        response = self.client.get(self.url + "?q=ali")
        self.assertContains(response, "alice")
        self.assertNotContains(response, "bob")

    def test_search_by_first_name_and_email(self):
        self.assertContains(self.client.get(self.url + "?q=robert"), "bob")
        self.assertContains(self.client.get(self.url + "?q=rob@example"), "bob")

    def test_the_search_box_keeps_what_you_typed(self):
        self.assertContains(self.client.get(self.url + "?q=ali"), 'value="ali"')

    def test_search_still_needs_the_manage_users_key(self):
        User.objects.create_user("plain", password="x")
        self.client.logout()
        self.client.login(username="plain", password="x")
        self.assertEqual(self.client.get(self.url + "?q=ali").status_code, 403)


class AuditFilterTests(TestCase):
    def setUp(self):
        User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")
        self.url = reverse("core:audit_list")
        CompanyProfile.load()  # the app creates this on the first page view; do it now so it can't sneak into the log mid-test
        AuditLog.objects.all().delete()
        rows = [
            ("created", "Customer", "Acme Corp"),
            ("updated", "Customer", "Globex Ltd"),
            ("deleted", "Lead", "Dewi Lestari"),
        ]
        AuditLog.objects.bulk_create(
            AuditLog(action=a, model_name=m, object_id=str(i), object_repr=r)
            for i, (a, m, r) in enumerate(rows)
        )

    def test_search_by_record_name(self):
        response = self.client.get(self.url + "?q=acme")
        self.assertContains(response, "Acme Corp")
        self.assertNotContains(response, "Globex")

    def test_filter_by_action(self):
        response = self.client.get(self.url + "?action=deleted")
        self.assertContains(response, "Dewi Lestari")
        self.assertNotContains(response, "Acme Corp")

    def test_filter_by_record_type(self):
        response = self.client.get(self.url + "?model=Customer")
        self.assertContains(response, "Acme Corp")
        self.assertContains(response, "Globex Ltd")
        self.assertNotContains(response, "Dewi")

    def test_an_unknown_record_type_matches_nothing(self):
        self.assertContains(self.client.get(self.url + "?model=Nope"), "Nothing logged yet.")

    def test_a_made_up_action_is_ignored_not_a_crash(self):
        response = self.client.get(self.url + "?action=explode")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Acme Corp")

    def test_record_type_dropdown_lists_each_type_once(self):
        response = self.client.get(self.url)
        self.assertEqual(list(response.context["model_names"]), ["Customer", "Lead"])

    def test_filters_survive_going_to_the_next_page(self):
        AuditLog.objects.bulk_create(
            AuditLog(action="created", model_name="Thing", object_id=str(i), object_repr=f"Thing {i}")
            for i in range(60)
        )
        response = self.client.get(self.url + "?model=Thing")
        self.assertContains(response, 'href="?model=Thing&amp;page=2"')


class EveryPagedListIsOrderedTests(TestCase):
    """Paging an unordered list can repeat or skip rows between pages. Catch that early."""

    def test_no_paged_list_triggers_the_unordered_warning(self):
        User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")
        names = [
            "sales:customer_list", "sales:product_list", "sales:lead_list", "sales:quote_list",
            "marketing:campaign_list", "hrd:employee_list", "hrd:leave_all", "hrd:opening_list",
            "stock:item_list", "stock:movement_list", "purchasing:order_list", "purchasing:supplier_list",
            "accounting:expense_list", "accounting:category_list", "core:user_list", "core:audit_list", "core:notification_list",
        ]
        for name in names:
            with self.subTest(page=name), warnings.catch_warnings():
                warnings.simplefilter("error", RuntimeWarning)
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)


# ---------------------------------------------------------------------------
# The seed_demo command
# ---------------------------------------------------------------------------

from io import StringIO  # noqa: E402

from django.core.management import CommandError, call_command  # noqa: E402
from django.test import override_settings  # noqa: E402,F811

from apps.hrd.models import Department, Employee, LeaveRequest, LeaveType, Position  # noqa: E402


def run_seed_demo(*args):
    out = StringIO()
    call_command("seed_demo", *args, stdout=out)
    return out.getvalue()


class SeedDemoTests(TestCase):
    def test_billing_samples_cover_paid_partly_paid_and_unpaid(self):
        run_seed_demo()
        self.assertEqual(
            sorted(Invoice.objects.values_list("status", flat=True)), ["paid", "partly_paid", "unpaid"])
        counts = (Customer.objects.count(), Quote.objects.count(), Invoice.objects.count(), Payment.objects.count())
        run_seed_demo()
        self.assertEqual(
            counts, (Customer.objects.count(), Quote.objects.count(), Invoice.objects.count(), Payment.objects.count()))

    @override_settings(DEBUG=True)
    def test_logins_added_later_take_over_the_demo_sales_records(self):
        run_seed_demo()
        run_seed_demo("--with-logins")
        rep = User.objects.get(username="rina.wulandari")
        self.assertEqual(Invoice.objects.filter(owner=rep).count(), 3)

    @override_settings(DEBUG=True)
    def test_every_board_and_campaign_page_has_something_on_it(self):
        from apps.marketing.models import Campaign, ContentItem
        from apps.marketing.results import campaign_results
        from apps.sales.models import Lead, Opportunity
        models = (Campaign, ContentItem, Lead, Opportunity)
        run_seed_demo()
        counts = [model.objects.count() for model in models]
        self.assertEqual(set(Opportunity.objects.order_by().values_list("stage", flat=True)), set(Opportunity.Stage.values))
        self.assertEqual(set(Lead.objects.order_by().values_list("status", flat=True)), set(Lead.Status.values))
        run_seed_demo("--with-logins")  # logins made later take over the records nobody owns
        self.assertEqual([model.objects.count() for model in models], counts)
        self.assertFalse(Campaign.objects.filter(owner=None).exists() or ContentItem.objects.filter(assignee=None).exists())
        self.assertFalse(Lead.objects.filter(owner=None).exists() or Opportunity.objects.filter(owner=None).exists())
        self.assertEqual(Opportunity.objects.filter(owner__username="rina.wulandari").count(), 4)
        won = campaign_results(Campaign.objects.get(name="Demo: Office fit-out webinar"))
        self.assertEqual((won["leads"], won["deals_won"]), (1, 1))

    def test_creates_a_complete_sample_company(self):
        run_seed_demo()
        self.assertEqual(Department.objects.count(), 6)
        self.assertEqual(Position.objects.count(), 13)
        self.assertEqual(LeaveType.objects.count(), 4)
        self.assertEqual(Employee.objects.count(), 16)
        self.assertEqual(LeaveRequest.objects.count(), 7)

    def test_attendance_samples_include_a_forgotten_check_out_and_are_not_duplicated(self):
        from apps.hrd.models import Attendance
        run_seed_demo()
        total = Attendance.objects.count()
        self.assertGreater(total, 50)
        self.assertTrue(Attendance.objects.filter(check_out__isnull=True, work_date__lt=timezone.localdate()).exists())
        run_seed_demo()
        self.assertEqual(Attendance.objects.count(), total)

    def test_forgotten_check_out_exists_whatever_day_of_the_week_it_is(self):
        from datetime import date

        from django.db import transaction

        from apps.hrd.models import Attendance
        for day in range(14, 21):  # Mon 14 Dec 2026 to Sun 20 Dec 2026
            today = date(2026, 12, day)
            with self.subTest(today=today), transaction.atomic():
                with mock.patch("django.utils.timezone.localdate", return_value=today):
                    run_seed_demo()
                self.assertTrue(
                    Attendance.objects.filter(check_out__isnull=True, work_date__lt=today).exists()
                )
                transaction.set_rollback(True)

    def test_payslips_last_month_published_this_month_draft(self):
        from datetime import date

        from apps.hrd.models import Payslip
        with mock.patch("django.utils.timezone.localdate", return_value=date(2027, 1, 31)):
            run_seed_demo()
            self.assertEqual(
                set(Payslip.objects.order_by().values_list("month", "status")),
                {(date(2026, 12, 1), "published"), (date(2027, 1, 1), "draft")},
            )
            self.assertEqual(Payslip.objects.count(), 30)  # 15 people still here, two months each
            run_seed_demo()
            self.assertEqual(Payslip.objects.count(), 30)
        self.assertFalse(Payslip.objects.filter(employee__status="resigned").exists())

    def test_recruitment_samples_cover_every_stage_and_are_not_duplicated(self):
        from apps.hrd.models import Candidate, JobOpening
        run_seed_demo()
        self.assertEqual(set(Candidate.objects.order_by().values_list("stage", flat=True)), set(Candidate.Stage.values))
        run_seed_demo()
        self.assertEqual((JobOpening.objects.count(), Candidate.objects.count()), (2, 6))

    def test_no_payslip_for_a_month_before_someone_was_hired(self):
        from datetime import date

        from apps.hrd.models import Payslip
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 10, 10)):
            run_seed_demo()
        newcomer = Payslip.objects.filter(employee__employee_number="DEMO-010")  # hired 1 Oct 2026
        self.assertEqual(list(newcomer.values_list("month", flat=True)), [date(2026, 10, 1)])

    def test_running_it_twice_adds_nothing(self):
        run_seed_demo()
        counts = (Department.objects.count(), Position.objects.count(), Employee.objects.count(), LeaveRequest.objects.count())
        output = run_seed_demo()
        self.assertEqual(
            counts,
            (Department.objects.count(), Position.objects.count(), Employee.objects.count(), LeaveRequest.objects.count()),
        )
        self.assertIn("already there", output)

    def test_every_manager_is_in_a_manager_level_position(self):
        """So the Manager dropdown on the employee form offers the whole demo hierarchy."""
        run_seed_demo()
        managers = Employee.objects.filter(reports__isnull=False).distinct()
        self.assertGreaterEqual(managers.count(), 6)
        for manager in managers:
            self.assertTrue(manager.position.is_managerial, manager)

    def test_the_chief_has_no_manager_and_everyone_else_does(self):
        run_seed_demo()
        self.assertIsNone(Employee.objects.get(employee_number="DEMO-001").manager)
        self.assertFalse(Employee.objects.exclude(employee_number="DEMO-001").filter(manager__isnull=True).exists())

    def test_demo_people_never_clash_with_real_employee_numbers(self):
        run_seed_demo()
        self.assertFalse(Employee.objects.exclude(employee_number__startswith="DEMO-").exists())

    def test_it_leaves_existing_real_data_alone(self):
        sales = Department.objects.create(name="Sales", description="my own text")
        run_seed_demo()
        sales.refresh_from_db()
        self.assertEqual(sales.description, "my own text")
        self.assertEqual(Department.objects.filter(name="Sales").count(), 1)

    def test_no_logins_unless_asked(self):
        run_seed_demo()
        self.assertEqual(User.objects.count(), 0)

    def test_logins_are_refused_when_debug_is_off(self):
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            run_seed_demo("--with-logins")
        self.assertEqual(User.objects.count(), 0)

    @override_settings(DEBUG=True)
    def test_logins_work_and_are_not_duplicated(self):
        output = run_seed_demo("--with-logins")
        self.assertIn("demo-pass-123", output)
        self.assertEqual(User.objects.count(), 11)
        self.assertTrue(self.client.login(username="siti.rahma", password="demo-pass-123"))
        self.assertEqual(self.client.get(reverse("hrd:employee_list")).status_code, 200)
        hr_manager = User.objects.get(username="siti.rahma")
        self.assertEqual(hr_manager.employee.employee_number, "DEMO-002")
        run_seed_demo("--with-logins")
        self.assertEqual(User.objects.count(), 11)


# ---------------------------------------------------------------------------
# Guard rails for people extending the template
# ---------------------------------------------------------------------------

from unittest import mock  # noqa: E402

from django.apps import apps as django_apps  # noqa: E402
from django.db.models.signals import post_save  # noqa: E402

from . import audit  # noqa: E402
from .models import ModuleAccess  # noqa: E402


class EveryModelIsAuditedTests(TestCase):
    """A new model that nobody registered with the audit log would change silently."""

    def test_every_app_model_is_registered(self):
        skip = {AuditLog, ModuleAccess}  # the log itself, and the permissions-only holder
        missing = []
        for model in django_apps.get_models():
            if not model.__module__.startswith("apps.") or model in skip:
                continue
            if audit._after_save not in post_save._live_receivers(model)[0]:
                missing.append(model.__name__)
        self.assertEqual(missing, [], "Add these to audit.register(...) in their apps.py")


class SeedRolesErrorTests(TestCase):
    def test_a_misspelt_key_is_named_in_the_error(self):
        with mock.patch.dict(
            "apps.core.management.commands.seed_roles.ROLES",
            {"Broken role": ["sales.view_custmer"]},
            clear=True,
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command("seed_roles", stdout=StringIO())
        self.assertIn("sales.view_custmer", str(ctx.exception))
        self.assertIn("Broken role", str(ctx.exception))


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

from .models import Notification  # noqa: E402
from .notifications import notify  # noqa: E402


class NotificationTests(TestCase):
    def setUp(self):
        self.ann = User.objects.create_user("ann", password="x")  # no role, no keys
        self.bob = User.objects.create_user("bob", password="x")
        self.client.login(username="ann", password="x")
        self.list = reverse("core:notification_list")

    def open(self, notification):
        return self.client.post(reverse("core:notification_open", args=[notification.pk]))

    def test_everyone_sees_only_their_own_messages_and_count(self):
        notify(self.ann, "For Ann")
        notify(self.ann, "Also for Ann")
        notify(self.bob, "For Bob")
        page = self.client.get(self.list)
        self.assertContains(page, "For Ann")
        self.assertNotContains(page, "For Bob")
        self.assertContains(page, "Notifications, 2 unread")

    def test_no_number_on_the_bell_when_all_is_read(self):
        self.assertNotContains(self.client.get(self.list), "unread")

    def test_opening_marks_it_read_and_goes_to_the_page(self):
        message = notify(self.ann, "Hi", reverse("hrd:my_leave"))
        other = notify(self.ann, "Later")
        self.assertFalse(message.is_read)
        self.assertRedirects(self.open(message), reverse("hrd:my_leave"))
        message.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((message.is_read, other.is_read), (True, False))
        self.assertContains(self.client.get(self.list), "Notifications, 1 unread")
        first_time = message.read_at
        self.open(message)
        message.refresh_from_db()
        self.assertEqual(message.read_at, first_time)

    def test_a_message_without_a_page_returns_to_the_list(self):
        self.assertRedirects(self.open(notify(self.ann, "Hi")), self.list)

    def test_someone_elses_message_is_a_404_and_stays_unread(self):
        message = notify(self.bob, "For Bob")
        self.assertEqual(self.open(message).status_code, 404)
        message.refresh_from_db()
        self.assertFalse(message.is_read)

    def test_mark_all_as_read_touches_only_your_own(self):
        for user in (self.ann, self.ann, self.bob):
            notify(user, "Hi")
        self.client.post(reverse("core:notification_read_all"))
        self.assertEqual(self.ann.notifications.filter(read_at__isnull=True).count(), 0)
        self.assertEqual(self.bob.notifications.filter(read_at__isnull=True).count(), 1)

    def test_login_needed_and_changes_are_post_only(self):
        message = notify(self.ann, "Hi")
        urls = [reverse("core:notification_open", args=[message.pk]), reverse("core:notification_read_all")]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 405)
        self.client.logout()
        for url in urls:
            self.assertIn("/accounts/login/", self.client.post(url).url)
        self.assertIn("/accounts/login/", self.client.get(self.list).url)
        message.refresh_from_db()
        self.assertFalse(message.is_read)

    def test_nobody_to_tell_and_very_long_text_are_no_problem(self):
        self.assertIsNone(notify(None, "Hi"))
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(len(notify(self.ann, "x" * 500).text), 200)


# ---------------------------------------------------------------------------
# Attachments
# ---------------------------------------------------------------------------

import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from datetime import date  # noqa: E402

from django.contrib.auth.models import Permission  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from apps.hrd.models import Candidate, JobOpening  # noqa: E402

from .models import Attachment  # noqa: E402

PDF = b"%PDF-1.4 a tiny test file"


class AttachmentTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()  # a fresh folder per test, never the real media folder
        media_override = override_settings(MEDIA_ROOT=self.media)
        media_override.enable()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.addCleanup(media_override.disable)
        dept = Department.objects.create(name="Ops")
        self.position = Position.objects.create(title="Clerk", department=dept)
        self.emp = Employee.objects.create(
            employee_number="E1", first_name="Ann", last_name="Lee", email="ann@example.com",
            department=dept, position=self.position, hire_date=date(2024, 1, 1),
        )
        self.page = reverse("hrd:employee_detail", args=[self.emp.pk])
        self.user = User.objects.create_user("u", password="x")
        self.client.login(username="u", password="x")

    def keys(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename=codename))

    def upload(self, record=None, name="contract.pdf", content=PDF, field="file"):
        record = record or self.emp
        from django.contrib.contenttypes.models import ContentType
        url = reverse("core:attachment_add", args=[ContentType.objects.get_for_model(record).pk, record.pk])
        data = {field: SimpleUploadedFile(name, content)} if content is not None else {}
        return self.client.post(url, data, follow=True)

    def attach(self, record=None, name="contract.pdf"):
        from django.core.files.base import ContentFile
        return Attachment.objects.create(
            record=record or self.emp, file=ContentFile(PDF, name=name), original_name=name, size=len(PDF),
        )

    def disk_files(self):
        folder = os.path.join(self.media, "attachments")
        return os.listdir(folder) if os.path.isdir(folder) else []

    # --- the happy path
    def test_hr_uploads_sees_and_downloads_a_file(self):
        self.keys("view_employee", "change_employee")
        response = self.upload()
        self.assertContains(response, "Attached contract.pdf.")
        self.assertContains(response, "contract.pdf</a>")
        attachment = Attachment.objects.get()
        self.assertEqual((attachment.record, attachment.size, attachment.uploaded_by), (self.emp, len(PDF), self.user))
        self.assertNotIn("contract", attachment.file.name)  # random name on disk
        download = self.client.get(reverse("core:attachment_download", args=[attachment.pk]))
        self.assertEqual(b"".join(download.streaming_content), PDF)
        self.assertIn('attachment; filename="contract.pdf"', download["Content-Disposition"])
        self.assertTrue(AuditLog.objects.filter(model_name="Attachment", action="created").exists())

    def test_every_allowed_type_with_real_content_is_accepted(self):
        self.keys("view_employee", "change_employee")
        for name, content in (
            ("a.png", b"\x89PNG\r\n\x1a\nrest"), ("a.JPG", b"\xff\xd8\xff\xe0rest"), ("a.docx", b"PK\x03\x04rest"),
            ("a.xlsx", b"PK\x03\x04rest"), ("a.txt", b"hello"), ("a.csv", b"a,b\n1,2"), ("a.pdf", PDF),
        ):
            with self.subTest(name=name):
                self.assertContains(self.upload(name=name, content=content), f"Attached {name}.")
        self.assertEqual(Attachment.objects.count(), 7)

    def test_wrong_big_empty_or_disguised_files_are_refused(self):
        self.keys("view_employee", "change_employee")
        with override_settings(ATTACHMENT_MAX_MB=1):
            for name, content, message in (
                ("run.exe", b"MZ...", "be attached. Allowed"),
                ("page.html", b"<script>", "be attached. Allowed"),
                ("noext", b"hello", "without an extension"),
                ("run.pdf", b"MZ... not a pdf", "not really a pdf"),
                ("photo.png", PDF, "not really a png"),
                ("data.txt", b"ab\x00cd", "not plain text"),
                ("empty.pdf", b"", "empty"),
                ("huge.pdf", PDF + b"x" * (1024 * 1024), "too big"),
            ):
                with self.subTest(name=name):
                    self.assertContains(self.upload(name=name, content=content), message)
        self.assertContains(self.upload(content=None), "Choose a file first")
        self.assertFalse(Attachment.objects.exists())
        self.assertEqual(self.disk_files(), [])

    def test_a_path_in_the_file_name_is_stripped(self):
        self.keys("view_employee", "change_employee")
        self.upload(name="../../evil.pdf")
        attachment = Attachment.objects.get()
        self.assertEqual(attachment.original_name, "evil.pdf")
        self.assertTrue(attachment.file.name.startswith("attachments/"))

    def test_delete_removes_the_row_and_the_file(self):
        self.keys("view_employee", "change_employee")
        self.upload()
        attachment = Attachment.objects.get()
        self.assertEqual(len(self.disk_files()), 1)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("core:attachment_delete", args=[attachment.pk]), follow=True)
        self.assertContains(response, "Deleted contract.pdf.")
        self.assertFalse(Attachment.objects.exists())
        self.assertEqual(self.disk_files(), [])

    # --- who may do what
    def test_people_who_can_only_view_employees_see_no_files(self):
        """Finance and Company Admin can view employees, but contracts and IDs are HR's business."""
        attachment = self.attach()
        self.keys("view_employee")
        self.assertNotContains(self.client.get(self.page), "Attachments")
        self.assertEqual(self.client.get(reverse("core:attachment_download", args=[attachment.pk])).status_code, 404)
        self.assertEqual(self.upload().status_code, 404)
        self.assertEqual(self.client.post(reverse("core:attachment_delete", args=[attachment.pk])).status_code, 404)
        self.assertEqual(Attachment.objects.count(), 1)

    def test_candidate_files_viewers_can_download_but_not_change(self):
        opening = JobOpening.objects.create(position=self.position)
        candidate = Candidate.objects.create(opening=opening, first_name="Bob", email="bob@example.com")
        attachment = self.attach(candidate, "cv.pdf")
        self.keys("view_candidate")
        page = self.client.get(reverse("hrd:candidate_detail", args=[candidate.pk]))
        self.assertContains(page, "cv.pdf</a>")
        self.assertNotContains(page, 'type="file"')
        self.assertNotContains(page, "Delete</button>")
        self.assertEqual(self.client.get(reverse("core:attachment_download", args=[attachment.pk])).status_code, 200)
        self.assertEqual(self.upload(candidate, "x.pdf").status_code, 403)
        self.assertEqual(self.client.post(reverse("core:attachment_delete", args=[attachment.pk])).status_code, 403)
        self.assertEqual(Attachment.objects.count(), 1)

    def test_candidate_page_and_its_link(self):
        opening = JobOpening.objects.create(position=self.position)
        candidate = Candidate.objects.create(opening=opening, first_name="Bob", email="bob@example.com")
        url = reverse("hrd:candidate_detail", args=[candidate.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.keys("view_candidate", "view_jobopening")
        self.assertContains(self.client.get(url), "bob@example.com")
        self.assertContains(self.client.get(reverse("hrd:opening_detail", args=[opening.pk])), f'href="{url}"')

    def test_only_records_that_allow_files_and_that_exist(self):
        from django.contrib.contenttypes.models import ContentType
        self.keys("view_employee", "change_employee", "change_department")
        department = ContentType.objects.get_for_model(Department)
        url = reverse("core:attachment_add", args=[department.pk, Department.objects.get().pk])
        self.assertEqual(self.client.post(url, {"file": SimpleUploadedFile("a.pdf", PDF)}).status_code, 404)
        missing = reverse("core:attachment_add", args=[ContentType.objects.get_for_model(Employee).pk, 99999])
        self.assertEqual(self.client.post(missing, {"file": SimpleUploadedFile("a.pdf", PDF)}).status_code, 404)
        self.assertEqual(self.client.get(reverse("core:attachment_download", args=[99999])).status_code, 404)
        self.assertFalse(Attachment.objects.exists())

    def test_a_file_missing_from_disk_is_a_404_not_a_crash(self):
        attachment = self.attach()
        os.remove(attachment.file.path)
        self.keys("view_employee", "change_employee")
        self.assertEqual(self.client.get(reverse("core:attachment_download", args=[attachment.pk])).status_code, 404)

    def test_changes_are_post_only_and_need_a_login(self):
        attachment = self.attach()
        self.keys("view_employee", "change_employee")
        from django.contrib.contenttypes.models import ContentType
        add = reverse("core:attachment_add", args=[ContentType.objects.get_for_model(Employee).pk, self.emp.pk])
        delete = reverse("core:attachment_delete", args=[attachment.pk])
        self.assertEqual(self.client.get(add).status_code, 405)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.client.logout()
        for response in (self.client.post(add), self.client.post(delete), self.client.get(reverse("core:attachment_download", args=[attachment.pk]))):
            self.assertIn("/accounts/login/", response.url)
        self.assertEqual(Attachment.objects.count(), 1)

    def test_employee_files_are_for_the_hr_roles_that_edit_employees(self):
        call_command("seed_roles", verbosity=0)
        holders = set(Group.objects.filter(permissions__codename="change_employee").values_list("name", flat=True))
        self.assertEqual(holders, {"Super Admin", "HR Manager", "HR Staff"})


# ---------------------------------------------------------------------------
# CSV export and import
# ---------------------------------------------------------------------------

import csv as csv_module  # noqa: E402

from django.utils.html import escape  # noqa: E402

from . import csv_tools  # noqa: E402


def csv_rows(response):
    text = b"".join(response.streaming_content if response.streaming else [response.content]).decode("utf-8")
    assert text.startswith("\ufeff"), "Excel needs the UTF-8 marker"
    return list(csv_module.reader(text[1:].splitlines()))


def upload(text, name="people.csv"):
    return SimpleUploadedFile(name, text.encode("utf-8"))


class CsvToolsTests(TestCase):
    def setUp(self):
        from apps.hrd.imports import EmployeeImport
        self.importer = EmployeeImport()
        self.header = ",".join(self.importer.required)

    def read(self, text):
        return csv_tools.read(upload(text), self.importer)[1]

    def test_cells_that_excel_would_run_as_a_formula_are_made_harmless(self):
        for text in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx"):
            self.assertEqual(csv_tools.safe_cell(text), "'" + text)
        self.assertEqual((csv_tools.safe_cell("Ann"), csv_tools.safe_cell(None), csv_tools.safe_cell(3)), ("Ann", "", "3"))

    def test_negative_numbers_stay_numbers_but_text_does_not_become_a_formula(self):
        self.assertEqual([csv_tools.safe_cell(v) for v in (Decimal("-5.00"), -5, "-5+1", "=A1")], ["-5.00", "-5", "'-5+1", "'=A1"])

    def test_commas_semicolons_excel_marker_and_messy_headers_are_read(self):
        row = "E1,Ann,Lee,ann@x.com,Ops,Clerk,2026-01-05"
        expected = dict(zip(self.importer.required, row.split(",")))
        self.assertEqual(self.read(self.header + "\n" + row + "\n\n"), [expected])
        self.assertEqual(self.read("\ufeff" + self.header.replace(",", ";") + "\n" + row.replace(",", ";")), [expected])
        messy = self.header.replace("first_name", " First Name ").upper()
        self.assertEqual(self.read(messy + "\n" + row), [expected])

    def test_whole_files_that_cannot_work_are_refused_with_a_reason(self):
        cases = [
            ("", "empty"),
            (self.header + "\n", "no rows"),
            ("employee_number,first_name\nE1,Ann", "missing: last_name"),
            (self.header + ",shoe_size\nE1,Ann,Lee,a@x.com,Ops,Clerk,2026-01-05,42", "not known: shoe_size"),
        ]
        for text, message in cases:
            with self.subTest(message=message), self.assertRaisesMessage(csv_tools.CsvRefused, message):
                self.read(text)
        with self.assertRaisesMessage(csv_tools.CsvRefused, "CSV UTF-8"):
            csv_tools.read(SimpleUploadedFile("x.csv", "Müller".encode("cp1252")), self.importer)
        with mock.patch.object(csv_tools, "MAX_ROWS", 2), self.assertRaisesMessage(csv_tools.CsvRefused, "more than 2 rows"):
            self.read(self.header + "\n" + "\n".join(["E,A,L,a@x.com,O,C,2026-01-01"] * 3))
        with mock.patch.object(csv_tools, "MAX_BYTES", 10), self.assertRaisesMessage(csv_tools.CsvRefused, "too big"):
            self.read(self.header)

    def test_dates_only_in_the_unambiguous_form_and_choices_by_value_or_label(self):
        self.assertEqual(csv_tools.iso_date("2026-04-03"), date(2026, 4, 3))
        self.assertIsNone(csv_tools.iso_date("03/04/2026"))
        statuses = Employee.Status.choices
        self.assertEqual(csv_tools.choice("On leave", statuses, "x"), "on_leave")
        self.assertEqual(csv_tools.choice("ACTIVE", statuses, "x"), "active")
        self.assertEqual(csv_tools.choice("", statuses, "probation"), "probation")


class EmployeeImportTests(TestCase):
    HEADER = "employee_number,first_name,last_name,email,department,position,hire_date,manager,status"

    def setUp(self):
        self.ops = Department.objects.create(name="Operations")
        self.clerk = Position.objects.create(title="Clerk", department=self.ops)
        self.boss_pos = Position.objects.create(title="Head", department=self.ops, is_managerial=True)
        Position.objects.create(title="Driver", department=Department.objects.create(name="Logistics"))
        self.boss = Employee.objects.create(
            employee_number="B1", first_name="Bo", last_name="Ss", email="boss@x.com",
            department=self.ops, position=self.boss_pos, hire_date=date(2020, 1, 1), status="active",
        )
        self.user = User.objects.create_user("hr", password="x")
        for codename in ("add_employee", "view_employee"):
            self.user.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename=codename))
        self.client.login(username="hr", password="x")
        self.url = reverse("core:csv_import", args=["employees"])

    def preview(self, *lines):
        return self.client.post(self.url, {"file": upload("\n".join((self.HEADER,) + lines))})

    def confirm(self):
        return self.client.post(self.url, {"confirm": "1"}, follow=True)

    def test_a_clean_file_is_previewed_then_saved_on_confirm(self):
        page = self.preview(
            "E1,Ann,Lee,ann@x.com,operations,clerk,2026-01-05,B1,On leave",
            "E2,Cy,Ng,cy@x.com,Operations,Clerk,2026-02-01,,",
        )
        self.assertContains(page, "All 2 rows look fine")
        self.assertContains(page, "Import 2 rows")
        self.assertEqual(Employee.objects.count(), 1)  # nothing saved by the preview
        self.assertContains(self.confirm(), "Imported 2 rows.")
        ann, cy = Employee.objects.get(employee_number="E1"), Employee.objects.get(employee_number="E2")
        self.assertEqual((ann.department, ann.position, ann.manager, ann.status, ann.hire_date), (self.ops, self.clerk, self.boss, "on_leave", date(2026, 1, 5)))
        self.assertEqual((cy.manager, cy.status), (None, "probation"))
        self.assertNotIn("csv_import_employees", self.client.session)
        self.assertEqual(AuditLog.objects.filter(model_name="Employee", action="created").count(), 3)

    def test_every_problem_is_listed_per_line_and_nothing_is_saved(self):
        page = self.preview(
            "E1,Ann,Lee,ann@x.com,Marketing,Clerk,2026-01-05,,",
            "E2,Ann,Lee,ann2@x.com,Operations,Driver,2026-01-05,,",
            "E3,Ann,Lee,ann3@x.com,Operations,Clerk,03/04/2026,,",
            "E4,Ann,Lee,ann4@x.com,Operations,Clerk,2026-01-05,NOPE,",
            "B1,Ann,Lee,ann5@x.com,Operations,Clerk,2026-01-05,,",
            "E6,Ann,Lee,boss@x.com,Operations,Clerk,2026-01-05,,",
            "E7,Ann,Lee,not-an-email,Operations,Clerk,2026-01-05,,",
            "E8,Ann,Lee,ann8@x.com,Operations,Clerk,2026-01-05,,sleeping",
            "E9,Ann,Lee,dup@x.com,Operations,Clerk,2026-01-05,,",
            "E9,Ann,Lee,DUP@x.com,Operations,Clerk,2026-01-05,,",
        )
        for message in (
            'No department called "Marketing"', 'No position "Driver" in Operations', "Use the form 2026-12-31",
            'No employee number "NOPE"', "employee_number: Employee with this Employee number already exists",
            "email: Employee with this Email already exists", "Enter a valid email address",
            "Select a valid choice", "employee_number: same as line 10", "email: same as line 10",
            "9 of 10 rows need fixing",
        ):
            self.assertContains(page, escape(message))
        self.assertNotContains(page, "Import 10 rows")
        self.assertContains(self.confirm(), "need fixing")  # pressing confirm anyway changes nothing
        self.assertEqual(Employee.objects.count(), 1)

    def test_confirm_checks_again_and_saves_all_or_nothing(self):
        self.preview("E1,Ann,Lee,ann@x.com,Operations,Clerk,2026-01-05,,", "E2,Cy,Ng,cy@x.com,Operations,Clerk,2026-01-05,,")
        Employee.objects.create(  # someone else adds E2 between preview and confirm
            employee_number="E2", first_name="X", last_name="Y", email="x@x.com",
            department=self.ops, position=self.clerk, hire_date=date(2020, 1, 1),
        )
        self.assertContains(self.confirm(), "1 of 2 rows need fixing")
        self.assertFalse(Employee.objects.filter(employee_number="E1").exists())

    def test_confirm_without_a_preview_or_without_a_file(self):
        self.assertContains(self.confirm(), "preview expired")
        self.assertContains(self.client.post(self.url, {}), "Choose a CSV file first")

    def test_exported_file_imports_back(self):
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename="view_employee"))
        exported = self.client.get(reverse("hrd:employee_list"), {"export": "csv"})
        rows = csv_rows(exported)
        self.boss.delete()
        file = SimpleUploadedFile("back.csv", b"\xef\xbb\xbf" + "\n".join(",".join(r) for r in rows).encode())
        self.assertContains(self.client.post(self.url, {"file": file}), "All 1 row look fine")
        self.confirm()
        back = Employee.objects.get()
        self.assertEqual((back.employee_number, back.email, back.position, back.status), ("B1", "boss@x.com", self.boss_pos, "active"))

    def test_template_keys_and_unknown_kinds(self):
        self.assertEqual(csv_rows(self.client.get(self.url, {"template": "1"}))[0], EmployeeImport.required + EmployeeImport.optional)
        self.assertEqual(self.client.get(reverse("core:csv_import", args=["spaceships"])).status_code, 404)
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.url, {"template": "1"}).status_code, 403)
        self.assertEqual(self.preview("E1,Ann,Lee,ann@x.com,Operations,Clerk,2026-01-05,,").status_code, 403)
        self.client.logout()
        self.assertIn("/accounts/login/", self.client.get(self.url).url)
        self.assertEqual(Employee.objects.count(), 1)


from apps.hrd.imports import EmployeeImport  # noqa: E402


from django.contrib.staticfiles import finders  # noqa: E402

from .models import TemporaryPassword  # noqa: E402


class TemporaryPasswordTests(TestCase):
    """Someone else chose the password, so the person must pick their own before anything else."""

    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")

    def create_user(self, **extra):
        data = {"username": "ann", "password1": "S3cure-pass-91", "password2": "S3cure-pass-91", "role": ""}
        data.update(extra)
        self.client.post(reverse("core:user_create"), data)
        return User.objects.get(username="ann")

    def edit(self, user, **extra):
        data = {"first_name": "", "last_name": "", "email": "", "is_active": "on", "role": ""}
        data.update(extra)
        return self.client.post(reverse("core:user_edit", args=[user.pk]), data)

    def log_in_as_ann(self):
        self.client.logout()
        self.client.login(username="ann", password="S3cure-pass-91")

    def test_new_user_must_choose_a_password_before_anything_else(self):
        ann = self.create_user(temporary="on")
        self.assertEqual(ann.temporary_password.set_by, self.boss)
        self.log_in_as_ann()
        for url in (reverse("core:dashboard"), reverse("hrd:my_leave"), reverse("core:notification_list")):
            self.assertRedirects(self.client.get(url), reverse("password_change"), fetch_redirect_response=False)
        page = self.client.get(reverse("password_change"))
        self.assertContains(page, "Your password was set by someone else.")
        self.client.post(reverse("logout"))  # can always log out
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_choosing_a_new_password_frees_them(self):
        self.create_user(temporary="on")
        self.log_in_as_ann()
        wrong = self.client.post(reverse("password_change"), {
            "old_password": "nope", "new_password1": "An0ther-pass-77", "new_password2": "An0ther-pass-77",
        })
        self.assertEqual(wrong.status_code, 200)  # a failed try does not free them
        self.assertTrue(TemporaryPassword.objects.exists())
        self.client.post(reverse("password_change"), {
            "old_password": "S3cure-pass-91", "new_password1": "An0ther-pass-77", "new_password2": "An0ther-pass-77",
        })
        self.assertFalse(TemporaryPassword.objects.exists())
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("password_change")), "set by someone else")

    def test_unticked_means_no_forced_change(self):
        self.create_user()
        self.assertFalse(TemporaryPassword.objects.exists())
        self.log_in_as_ann()
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

    def test_htmx_clicks_are_sent_to_the_password_page_too(self):
        self.create_user(temporary="on")
        self.log_in_as_ann()
        response = self.client.get(reverse("core:dashboard"), headers={"HX-Request": "true"})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], reverse("password_change"))

    def test_admin_can_set_and_clear_it_when_editing(self):
        ann = User.objects.create_user("ann", password="S3cure-pass-91")
        self.edit(ann, temporary="on")
        self.assertTrue(TemporaryPassword.objects.filter(user=ann).exists())
        page = self.client.get(reverse("core:user_edit", args=[ann.pk]))
        self.assertContains(page, 'name="temporary" id="id_temporary" checked')  # shows what is stored
        self.edit(ann)
        self.assertFalse(TemporaryPassword.objects.filter(user=ann).exists())
        self.assertTrue(AuditLog.objects.filter(model_name="TemporaryPassword", action="deleted").exists())


class ConfirmDialogTests(TestCase):
    def test_every_page_loads_the_confirm_script(self):
        User.objects.create_user("emp", password="x")
        self.client.login(username="emp", password="x")
        self.assertContains(self.client.get(reverse("core:dashboard")), "js/confirm.js")
        self.assertIsNotNone(finders.find("js/confirm.js"))

    def test_no_page_uses_the_old_inline_confirm(self):
        from pathlib import Path
        from django.conf import settings
        for path in Path(settings.BASE_DIR, "templates").rglob("*.html"):
            self.assertNotIn("return confirm(", path.read_text(encoding="utf-8"), path)


from django.core.exceptions import ValidationError  # noqa: E402

from . import branding  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


class BrandingTests(TestCase):
    """A logo and a top bar colour in Company settings."""

    def setUp(self):
        self.media = tempfile.mkdtemp()  # a fresh folder per test, never the real media folder
        media_override = override_settings(MEDIA_ROOT=self.media)
        media_override.enable()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.addCleanup(media_override.disable)
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")

    def save(self, logo=None, colour="", **extra):
        data = {"name": "Acme", "currency": "USD", "timezone": "UTC", "fiscal_year_start_month": "1", "brand_colour": colour,
                "modules_on": ["hrd", "sales", "marketing", "stock", "purchasing", "accounting"]}
        if logo is not None:
            data["logo"] = logo
        data.update(extra)
        with self.captureOnCommitCallbacks(execute=True):  # run the "delete the old file" step
            return self.client.post(reverse("core:company_settings"), data)

    def png(self, name="logo.png", content=PNG):
        return SimpleUploadedFile(name, content, content_type="image/png")

    def logo_url(self):
        return reverse("core:company_logo", args=[CompanyProfile.load().logo_filename])

    def test_logo_shows_everywhere_and_is_served_to_anyone(self):
        self.assertEqual(self.save(self.png()).status_code, 302)
        url = self.logo_url()
        self.assertContains(self.client.get(reverse("core:dashboard")), url)
        self.client.logout()
        self.assertContains(self.client.get(reverse("login")), url)  # login page too
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(b"".join(response.streaming_content), PNG)

    def test_a_new_logo_replaces_the_old_file(self):
        self.save(self.png())
        old_url, old_name = self.logo_url(), CompanyProfile.load().logo.name
        self.save(self.png("new.png"))
        self.assertFalse(os.path.exists(os.path.join(self.media, old_name)))  # removed from disk
        self.assertEqual(self.client.get(old_url).status_code, 404)  # an old link shows nothing
        self.assertEqual(self.client.get(self.logo_url()).status_code, 200)

    def test_removing_the_logo(self):
        self.save(self.png())
        name = CompanyProfile.load().logo.name
        self.save(**{"logo-clear": "on"})
        self.assertFalse(CompanyProfile.load().logo)
        self.assertFalse(os.path.exists(os.path.join(self.media, name)))
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "/branding/logo/")

    def test_saving_other_settings_keeps_the_logo(self):
        self.save(self.png())
        name = CompanyProfile.load().logo.name
        self.save(colour="#1e3a8a")
        self.assertEqual(CompanyProfile.load().logo.name, name)
        self.assertTrue(os.path.exists(os.path.join(self.media, name)))

    def test_only_real_png_or_jpeg_under_1_mb(self):
        svg = SimpleUploadedFile("logo.svg", b"<svg onload='alert(1)'></svg>", content_type="image/svg+xml")
        self.assertContains(self.save(svg), "must be a PNG or JPEG")
        self.assertContains(self.save(self.png(content=b"<html>not an image</html>")), "not really a png")
        jpeg = SimpleUploadedFile("logo.JPG", b"\xff\xd8\xff\xe0" + b"\x00" * 20, content_type="image/jpeg")
        self.assertEqual(self.save(jpeg).status_code, 302)  # upper-case extension is fine
        with mock.patch.object(branding, "LOGO_MAX_BYTES", len(PNG) - 1):
            self.assertContains(self.save(self.png("big.png")), "too big")
        self.assertTrue(CompanyProfile.load().logo.name.endswith(".jpg"))  # the refused files changed nothing

    def test_top_bar_colour(self):
        self.save(colour="#1E3A8A")
        self.assertEqual(CompanyProfile.load().brand_colour, "#1e3a8a")
        self.assertContains(self.client.get(reverse("core:dashboard")), 'style="--brand: #1e3a8a"')
        self.save(colour="")
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "--brand:")

    def test_colours_white_text_cannot_be_read_on_are_refused(self):
        self.assertContains(self.save(colour="#ffff00"), "too light")
        self.assertContains(self.save(colour="red"), "Use the form #1e3a8a")
        self.assertContains(self.save(colour="#12345g"), "Use the form #1e3a8a")
        self.assertEqual(CompanyProfile.load().brand_colour, "")

    def test_contrast_follows_the_accessibility_guideline(self):
        self.assertAlmostEqual(branding.contrast_with_white("#000000"), 21)
        self.assertAlmostEqual(branding.contrast_with_white("#ffffff"), 1)
        branding.validate_brand_colour("#767676")  # 4.54: just dark enough
        with self.assertRaises(ValidationError):
            branding.validate_brand_colour("#777777")  # 4.48: just too light

    def test_logo_loads_on_the_password_page_of_someone_with_a_temporary_password(self):
        self.save(self.png())
        ann = User.objects.create_user("ann", password="S3cure-pass-91")
        TemporaryPassword.objects.create(user=ann)
        self.client.login(username="ann", password="S3cure-pass-91")
        self.assertEqual(self.client.get(self.logo_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)  # everything else still waits

    def test_no_logo_means_404(self):
        self.assertEqual(self.client.get(reverse("core:company_logo", args=["logo-x.png"])).status_code, 404)

    def test_printed_documents_carry_the_logo(self):
        self.save(self.png())
        customer = Customer.objects.create(name="Globex", owner=self.boss)
        quote = Quote.objects.create(customer=customer, owner=self.boss)
        self.assertContains(self.client.get(reverse("sales:quote_detail", args=[quote.pk])), self.logo_url(), count=2)  # bar + document


from django.urls import get_resolver  # noqa: E402

from apps.marketing.models import Campaign  # noqa: E402
from apps.sales.models import Lead  # noqa: E402

from . import modules  # noqa: E402


class ModuleSwitchTests(TestCase):
    """Company settings choose the modules in use. A module that is off is gone for everyone."""

    def setUp(self):
        self.media = tempfile.mkdtemp()
        media_override = override_settings(MEDIA_ROOT=self.media)
        media_override.enable()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.addCleanup(media_override.disable)
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")

    def turn_off(self, *keys):
        company = CompanyProfile.load()
        company.modules_off = list(keys)
        company.save()

    def save_settings(self, on):
        return self.client.post(reverse("core:company_settings"), {
            "name": "Acme", "currency": "USD", "timezone": "UTC", "fiscal_year_start_month": "1",
            "brand_colour": "", "modules_on": on,
        })

    def status(self, url):
        return self.client.get(url).status_code

    def test_all_modules_are_on_until_someone_turns_one_off(self):
        self.assertEqual(modules.switches(), {"hrd": True, "sales": True, "marketing": True, "stock": True, "purchasing": True, "accounting": True})
        page = self.client.get(reverse("core:company_settings"))
        for key in ("hrd", "sales", "marketing", "stock", "purchasing", "accounting"):
            self.assertContains(page, f'value="{key}" id="id_modules_on_', html=False)
        self.assertEqual(page.content.decode().count('name="modules_on"'), 6)
        self.assertEqual(page.content.decode().count(" checked"), 6)  # all of them ticked

    def test_turning_marketing_off_and_back_on(self):
        campaign = Campaign.objects.create(name="Spring", status="active", start_date=date(2026, 3, 1))
        self.assertEqual(self.save_settings(["hrd", "sales", "stock", "purchasing", "accounting"]).status_code, 302)
        self.assertEqual(CompanyProfile.load().modules_off, ["marketing"])
        self.assertTrue(AuditLog.objects.filter(model_name="CompanyProfile", changes__has_key="modules_off").exists())
        self.assertEqual(self.status(reverse("marketing:campaign_list")), 404)
        self.assertEqual(self.status(reverse("marketing:campaign_detail", args=[campaign.pk])), 404)
        self.save_settings(["hrd", "sales", "marketing", "stock", "purchasing", "accounting"])
        self.assertContains(self.client.get(reverse("marketing:campaign_detail", args=[campaign.pk])), "Spring")  # data kept

    def test_marketing_cannot_run_without_sales(self):
        response = self.save_settings(["hrd", "marketing"])
        self.assertContains(response, "Marketing needs Sales")
        self.assertEqual(CompanyProfile.load().modules_off, [])  # nothing saved

    def test_stock_cannot_run_without_sales(self):
        self.assertContains(self.save_settings(["hrd", "stock"]), "Stock needs Sales")
        self.assertEqual(CompanyProfile.load().modules_off, [])

    def test_purchasing_cannot_run_without_stock(self):
        self.assertContains(self.save_settings(["hrd", "sales", "purchasing"]), "Purchasing needs Stock")
        self.assertEqual(CompanyProfile.load().modules_off, [])

    def test_accounting_cannot_run_without_sales(self):
        self.assertContains(self.save_settings(["hrd", "accounting"]), "Accounting needs Sales")
        self.assertEqual(CompanyProfile.load().modules_off, [])

    def test_core_works_with_every_module_off(self):
        self.assertEqual(self.save_settings([]).status_code, 302)
        for name in ("core:dashboard", "core:user_list", "core:company_settings", "core:audit_list", "core:notification_list"):
            self.assertEqual(self.status(reverse(name)), 200, name)
        self.assertContains(self.client.get(reverse("core:dashboard")), "There is no module for you here.")

    def test_every_page_of_an_off_module_is_404_even_for_a_superuser(self):
        self.turn_off("hrd", "sales", "marketing", "stock", "purchasing", "accounting")
        for name in ("hrd:employee_list", "hrd:my_leave", "hrd:payslip_list", "sales:customer_list",
                     "sales:opportunity_board", "sales:invoice_list", "marketing:campaign_list",
                     "stock:item_list", "stock:movement_list", "purchasing:order_list",
                     "accounting:expense_list", "accounting:report"):
            self.assertEqual(self.status(reverse(name)), 404, name)

    def test_public_enquiry_form_closes_with_marketing(self):
        campaign = Campaign.objects.create(name="Spring", status="active", start_date=date(2026, 3, 1), capture_enabled=True)
        url = reverse("capture:form", args=[campaign.capture_token])
        self.client.logout()
        self.assertEqual(self.status(url), 200)
        self.turn_off("marketing")
        self.assertEqual(self.status(url), 404)
        self.assertEqual(self.client.post(url, {"first_name": "Bot"}).status_code, 404)

    def test_menus_and_dashboard_follow_the_switches(self):
        dashboard = self.client.get(reverse("core:dashboard"))
        self.assertContains(dashboard, reverse("hrd:my_leave"))
        self.assertContains(dashboard, reverse("sales:customer_list"))
        self.assertContains(dashboard, reverse("stock:item_list"))
        self.assertContains(dashboard, reverse("purchasing:order_list"))
        self.assertContains(dashboard, reverse("accounting:expense_list"))
        self.turn_off("hrd", "marketing", "stock", "purchasing", "accounting")
        dashboard = self.client.get(reverse("core:dashboard"))
        self.assertNotContains(dashboard, reverse("hrd:my_leave"))  # top bar
        self.assertNotContains(dashboard, reverse("hrd:employee_list"))  # card
        self.assertNotContains(dashboard, reverse("marketing:campaign_list"))
        self.assertContains(dashboard, reverse("sales:customer_list"))
        self.assertNotContains(dashboard, reverse("stock:item_list"))
        self.assertNotIn("hrd_stats", dashboard.context)
        self.assertNotIn("stock_stats", dashboard.context)
        self.assertNotContains(dashboard, reverse("purchasing:order_list"))
        self.assertNotIn("purchasing_stats", dashboard.context)
        self.assertNotContains(dashboard, reverse("accounting:expense_list"))
        self.assertNotIn("accounting_stats", dashboard.context)
        self.assertNotContains(self.client.get(reverse("core:user_list")), "<th class=\"p-3\">Employee</th>", html=False)

    def test_imports_and_files_of_an_off_module_are_404(self):
        dept = Department.objects.create(name="Ops")
        emp = Employee.objects.create(
            employee_number="E1", first_name="Ann", last_name="Lee", email="ann@example.com",
            department=dept, position=Position.objects.create(title="Clerk", department=dept), hire_date=date(2024, 1, 1),
        )
        file = Attachment.objects.create(record=emp, file=SimpleUploadedFile("a.pdf", PDF), original_name="a.pdf", size=len(PDF))
        self.assertEqual(self.status(reverse("core:attachment_download", args=[file.pk])), 200)
        self.assertEqual(self.status(reverse("core:csv_import", args=["employees"])), 200)
        self.turn_off("hrd")
        self.assertEqual(self.status(reverse("core:attachment_download", args=[file.pk])), 404)
        self.assertEqual(self.status(reverse("core:csv_import", args=["employees"])), 404)
        self.assertEqual(self.status(reverse("core:csv_import", args=["customers"])), 200)  # Sales is still on

    def test_lead_form_drops_campaigns_without_marketing_but_keeps_a_stored_one(self):
        campaign = Campaign.objects.create(name="Spring", status="active", start_date=date(2026, 3, 1))
        lead = Lead.objects.create(first_name="Jo", last_name="Lee", campaign=campaign, owner=self.boss)
        self.assertContains(self.client.get(reverse("sales:lead_create")), 'name="campaign"')
        self.turn_off("marketing")
        self.assertNotContains(self.client.get(reverse("sales:lead_create")), 'name="campaign"')
        self.client.post(reverse("sales:lead_edit", args=[lead.pk]), {
            "first_name": "Jo", "last_name": "Lee", "company": "", "email": "", "phone": "",
            "source": "other", "status": "new", "notes": "", "owner": self.boss.pk,
        })
        lead.refresh_from_db()
        self.assertEqual(lead.campaign, campaign)

    def test_every_module_url_namespace_has_a_switch(self):
        """A new module must be added to MODULES, or its pages would ignore the switch."""
        namespaces = set(get_resolver().namespace_dict) - {"core", "admin"}
        switched = {ns for m in modules.MODULES.values() for ns in m.namespaces}
        self.assertEqual(namespaces - switched, set())


import importlib  # noqa: E402

from django.apps import apps as global_apps  # noqa: E402


class SetupWizardTests(TestCase):
    """A brand-new install: the first admin login opens a short setup, step by step."""

    def setUp(self):
        self.media = tempfile.mkdtemp()
        media_override = override_settings(MEDIA_ROOT=self.media)
        media_override.enable()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.addCleanup(media_override.disable)
        self.boss = User.objects.create_superuser("boss", password="x")

    def log_in(self, username="boss"):
        """Through the real login page, so we land where a person would."""
        return self.client.post(reverse("login"), {"username": username, "password": "x"}, follow=True)

    def step(self, n, data=None):
        url = f"{reverse('core:setup')}?step={n}"
        return self.client.post(url, data or {}) if data is not None else self.client.get(url)

    def test_first_admin_login_opens_the_wizard(self):
        response = self.log_in()
        self.assertEqual(response.request["PATH_INFO"], reverse("core:setup"))
        self.assertContains(response, "Step 1 of 4: Your company")

    def test_once_finished_login_goes_to_the_dashboard(self):
        company = CompanyProfile.load()
        company.setup_done = True
        company.save()
        self.assertEqual(self.log_in().request["PATH_INFO"], reverse("core:dashboard"))

    def test_people_who_are_not_admins_never_see_it(self):
        User.objects.create_user("emp", password="x")
        self.assertEqual(self.log_in("emp").request["PATH_INFO"], reverse("core:dashboard"))
        self.assertEqual(self.step(1).status_code, 403)
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "Continue setup")

    def test_walking_through_all_steps(self):
        self.client.login(username="boss", password="x")
        response = self.step(1, {"name": "Kopi Nusantara", "currency": "IDR", "timezone": "Asia/Jakarta", "fiscal_year_start_month": "1"})
        self.assertRedirects(response, f"{reverse('core:setup')}?step=2", fetch_redirect_response=False)
        self.assertRedirects(self.step(2, {"brand_colour": ""}), f"{reverse('core:setup')}?step=3", fetch_redirect_response=False)
        self.assertRedirects(self.step(3, {"modules_on": ["hrd", "sales", "stock", "purchasing", "accounting"]}), f"{reverse('core:setup')}?step=4", fetch_redirect_response=False)
        last = self.step(4)
        self.assertContains(last, "No roles yet.")  # this test database has no roles
        self.assertContains(last, "Only you can log in so far.")
        self.assertRedirects(self.step(4, {}), reverse("core:dashboard"))
        company = CompanyProfile.load()
        self.assertEqual((company.name, company.currency, company.timezone), ("Kopi Nusantara", "IDR", "Asia/Jakarta"))
        self.assertEqual(company.modules_off, ["marketing"])
        self.assertTrue(company.setup_done)
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "Continue setup")

    def test_a_step_with_mistakes_stays_put_and_saves_nothing(self):
        self.client.login(username="boss", password="x")
        response = self.step(1, {"name": "", "currency": "IDR", "timezone": "UTC", "fiscal_year_start_month": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Step 1 of 4")
        self.assertEqual(CompanyProfile.load().currency, "USD")
        self.assertContains(self.step(3, {"modules_on": ["marketing"]}), "Marketing needs Sales")

    def test_each_step_changes_only_its_own_settings(self):
        company = CompanyProfile.load()
        company.modules_off, company.brand_colour, company.allow_self_approval = ["marketing"], "#1e3a8a", True
        company.save()
        self.client.login(username="boss", password="x")
        self.step(1, {"name": "Acme", "currency": "EUR", "timezone": "UTC", "fiscal_year_start_month": "1"})
        company = CompanyProfile.load()
        self.assertEqual((company.modules_off, company.brand_colour, company.allow_self_approval), (["marketing"], "#1e3a8a", True))
        page = self.step(2)
        self.assertNotContains(page, 'name="name"')
        self.assertNotContains(page, 'name="modules_on"')

    def test_the_checklist_notices_roles_and_users(self):
        Group.objects.create(name="Employee")
        User.objects.create_user("emp", password="x")
        self.client.login(username="boss", password="x")
        page = self.step(4)
        self.assertContains(page, "The roles are in place.")
        self.assertContains(page, "1 other login so far.")

    def test_an_odd_step_number_shows_step_1(self):
        self.client.login(username="boss", password="x")
        for odd in ("0", "9", "x", "-1"):
            self.assertContains(self.step(odd), "Step 1 of 4", msg_prefix=odd)

    def test_dashboard_reminds_admins_until_finished(self):
        self.client.login(username="boss", password="x")
        self.assertContains(self.client.get(reverse("core:dashboard")), "Continue setup")

    def test_updating_an_existing_install_skips_the_wizard(self):
        CompanyProfile.load()  # a company row from before this version
        migration = importlib.import_module("apps.core.migrations.0010_setup_done")
        migration.existing_installs_are_set_up(global_apps, None)
        self.assertTrue(CompanyProfile.load().setup_done)

from io import StringIO  # noqa: E402

from django.core.management import call_command  # noqa: E402

from apps.sales.models import Customer, Lead, Opportunity, Quote  # noqa: E402


class SeededRolePagesTests(TestCase):
    """The real roles from seed_roles, opening the real pages: each role gets what the README promises, no more."""

    ALL_SALES = {"Super Admin", "Company Admin", "Sales Manager", "Sales Rep", "Marketing Manager", "Finance"}
    SELLERS = {"Super Admin", "Sales Manager", "Sales Rep", "Marketing Manager"}
    HR = {"Super Admin", "HR Manager", "HR Staff"}
    PAGES = {  # page -> the only roles that may open it
        "sales:customer_list": ALL_SALES,
        "sales:lead_list": ALL_SALES,
        "sales:opportunity_board": ALL_SALES,
        "sales:quote_list": ALL_SALES,
        "sales:customer_create": SELLERS,
        "sales:lead_create": SELLERS,
        "sales:opportunity_create": SELLERS,
        "sales:quote_create": SELLERS,
        "sales:product_list": ALL_SALES - {"Marketing Manager"},
        "sales:product_create": {"Super Admin", "Sales Manager"},
        "sales:order_list": ALL_SALES - {"Marketing Manager"} | {"Stock Manager", "Stock Staff"},
        "sales:invoice_list": ALL_SALES - {"Marketing Manager"},
        "marketing:campaign_list": {"Super Admin", "Company Admin", "Sales Manager", "Marketing Manager", "Marketing Staff", "Finance"},
        "marketing:campaign_create": {"Super Admin", "Marketing Manager", "Marketing Staff"},
        "hrd:employee_list": HR | {"Company Admin", "Finance"},
        "hrd:employee_create": HR,
        "hrd:payslip_list": {"Super Admin", "HR Manager"},
        "hrd:payslip_create": {"Super Admin", "HR Manager"},
        "stock:item_list": ALL_SALES - {"Marketing Manager"} | {"Stock Manager", "Stock Staff", "Buyer"},
        "stock:movement_list": ALL_SALES - {"Marketing Manager"} | {"Stock Manager", "Stock Staff", "Buyer"},
        "stock:item_create": {"Super Admin", "Stock Manager"},
        "purchasing:order_list": {"Super Admin", "Company Admin", "Finance", "Stock Manager", "Stock Staff", "Buyer"},
        "purchasing:order_create": {"Super Admin", "Buyer"},
        "purchasing:supplier_create": {"Super Admin", "Buyer"},
        "accounting:expense_list": {"Super Admin", "Company Admin", "Finance"},
        "accounting:report": {"Super Admin", "Company Admin", "Finance"},
        "accounting:expense_create": {"Super Admin", "Finance"},
        "accounting:category_create": {"Super Admin", "Finance"},
        "core:user_list": {"Super Admin"},
        "core:audit_list": {"Super Admin"},
    }

    @classmethod
    def setUpTestData(cls):
        call_command("seed_roles", stdout=StringIO())
        cls.people = {}
        for role in Group.objects.all():
            cls.people[role.name] = User.objects.create_user(role.name.replace(" ", "").lower(), password="x")
            cls.people[role.name].groups.add(role)

    def test_each_role_opens_exactly_its_pages(self):
        for role, person in self.people.items():
            self.client.force_login(person)
            for page, allowed in self.PAGES.items():
                with self.subTest(role=role, page=page):
                    self.assertEqual(self.client.get(reverse(page)).status_code, 200 if role in allowed else 403)

    def test_no_dashboard_promises_a_module_that_is_not_there(self):
        for role, person in self.people.items():
            self.client.force_login(person)
            with self.subTest(role=role):
                self.assertNotContains(self.client.get(reverse("core:dashboard")), "coming soon")

    def test_reps_and_marketing_managers_see_only_their_own_records(self):
        boss = self.people["Super Admin"]
        customer = Customer.objects.create(name="Not Yours Ltd", owner=boss)
        others = {
            "sales:customer_detail": customer,
            "sales:lead_edit": Lead.objects.create(first_name="Not", last_name="Yours", owner=boss),
            "sales:opportunity_edit": Opportunity.objects.create(title="Not yours", customer=customer, owner=boss),
            "sales:quote_detail": Quote.objects.create(customer=customer, owner=boss),
        }
        for role in ("Sales Rep", "Marketing Manager"):
            self.client.force_login(self.people[role])
            for page, record in others.items():
                with self.subTest(role=role, page=page):
                    self.assertEqual(self.client.get(reverse(page, args=[record.pk])).status_code, 404)

    def test_reps_and_marketing_managers_can_take_a_lead_to_a_quote(self):
        for role in ("Sales Rep", "Marketing Manager"):
            with self.subTest(role=role):
                person = self.people[role]
                self.client.force_login(person)
                lead = Lead.objects.create(first_name="Ann", last_name="Lee", owner=person)
                self.client.post(reverse("sales:lead_convert", args=[lead.pk]), {
                    "new_customer_name": f"{role} Customer", "title": "Deal", "expected_value": "100",
                })
                customer = Customer.objects.get(name=f"{role} Customer")
                self.assertEqual(customer.owner, person)
                self.client.post(reverse("sales:quote_create"), {
                    "customer": customer.pk, "issue_date": "2026-12-01", "tax_rate": "0",
                    "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
                    "lines-0-description": "Work", "lines-0-quantity": "1", "lines-0-unit_price": "100",
                })
                self.assertEqual(Quote.objects.get(customer=customer).owner, person)


class LastAdminTests(TestCase):
    """Somebody must always be able to manage users."""

    def setUp(self):
        call_command("seed_roles", stdout=StringIO())
        self.admin_role = Group.objects.get(name="Super Admin")
        self.ann = User.objects.create_user("ann", password="x")
        self.ann.groups.add(self.admin_role)
        self.client.force_login(self.ann)

    def edit(self, user, role="", active=True):
        data = {"first_name": "New", "last_name": "", "email": "", "role": role and role.pk}
        return self.client.post(reverse("core:user_edit", args=[user.pk]), {**data, **({"is_active": "on"} if active else {})})

    def test_the_only_admin_cannot_be_switched_off_or_lose_the_role(self):
        User.objects.create_superuser("off", password="x", is_active=False)  # cannot log in, so does not count
        for change in ({"role": self.admin_role, "active": False}, {"role": ""}, {"role": Group.objects.get(name="Employee")}):
            with self.subTest(change=change):
                self.assertContains(self.edit(self.ann, **change), "the only login that can manage users")
                self.ann.refresh_from_db()
                self.assertTrue(self.ann.is_active)
                self.assertEqual(self.ann.groups.get(), self.admin_role)

    def test_other_edits_still_work(self):
        self.assertRedirects(self.edit(self.ann, role=self.admin_role), reverse("core:user_list"))
        emp = User.objects.create_user("emp", password="x")
        self.assertRedirects(self.edit(emp, active=False), reverse("core:user_list"))
        emp.refresh_from_db()
        self.assertFalse(emp.is_active)

    def test_with_a_second_admin_it_is_allowed(self):
        User.objects.create_superuser("root", password="x")
        self.assertEqual(self.edit(self.ann, role="", active=False).status_code, 302)
        self.ann.refresh_from_db()
        self.assertFalse(self.ann.is_active)


import re  # noqa: E402
from datetime import date, datetime  # noqa: E402
from datetime import timezone as dt_timezone  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from django.conf import settings as django_settings  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402
from django.utils import timezone  # noqa: E402

from . import clock  # noqa: E402


class CompanyTimezoneTests(TestCase):
    """The timezone in Company settings decides what "today" is and how times are shown."""

    LATE = datetime(2026, 12, 31, 23, 30, tzinfo=dt_timezone.utc)  # already 06:30 on 1 January in Jakarta

    def setUp(self):
        self.company = CompanyProfile.load()
        self.company.timezone, self.company.setup_done = "Asia/Jakarta", True
        self.company.save()
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.force_login(self.boss)

    def at(self, moment):
        return mock.patch("django.utils.timezone.now", return_value=moment)

    def settings_form(self, **changes):
        data = {"name": "Acme", "currency": "IDR", "timezone": "Asia/Jakarta", "fiscal_year_start_month": "1", "modules_on": ["hrd", "sales"]}
        return self.client.post(reverse("core:company_settings"), {**data, **changes})

    def test_check_in_uses_the_companys_day_and_time(self):
        from apps.hrd.models import Attendance, Department, Employee, Position
        dept = Department.objects.create(name="Ops")
        Employee.objects.create(
            employee_number="E1", first_name="Boss", last_name="Lee", email="b@example.com", department=dept, user=self.boss,
            position=Position.objects.create(title="Lead", department=dept), hire_date=date(2020, 1, 1),
        )
        with self.at(self.LATE):
            page = self.client.post(reverse("hrd:attendance_check_in"), follow=True)
        self.assertContains(page, "Checked in at 06:30.")
        self.assertEqual(Attendance.objects.get().work_date, date(2027, 1, 1))

    def test_the_timezone_is_put_back_after_each_page(self):
        with timezone.override("Asia/Tokyo"):  # a zone no other test uses, so a leftover can't hide the mistake
            self.client.get(reverse("core:dashboard"))
            self.assertEqual(timezone.get_current_timezone_name(), "Asia/Tokyo")

    def test_only_real_timezones_can_be_saved(self):
        self.assertContains(self.settings_form(timezone="Mars/Olympus"), "Select a valid choice")
        with self.assertRaises(ValidationError):  # the model refuses too
            CompanyProfile(timezone="Mars/Olympus").full_clean()
        self.assertEqual(self.settings_form(timezone="Europe/London").status_code, 302)
        self.assertEqual(CompanyProfile.load().timezone, "Europe/London")

    def test_an_unusual_but_real_timezone_in_use_stays_on_the_list(self):
        names = lambda current: [name for name, _label in clock.choices(current)]
        self.assertNotIn("EST5EDT", names("UTC"))
        self.assertIn("EST5EDT", names("EST5EDT"))

    def test_a_broken_stored_timezone_does_not_break_the_pages(self):
        CompanyProfile.objects.update(timezone="Mars/Olympus")
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

    def test_a_new_install_starts_with_the_server_setting(self):
        CompanyProfile.objects.all().delete()
        with override_settings(TIME_ZONE="Europe/London"):
            self.assertEqual(CompanyProfile.load().timezone, "Europe/London")

    def test_updating_keeps_the_times_people_already_saw(self):
        migration = importlib.import_module("apps.core.migrations.0011_company_timezone_works")
        for stored, after in (("UTC", "Europe/London"), ("Mars/Olympus", "Europe/London"), ("Asia/Jakarta", "Asia/Jakarta")):
            with self.subTest(stored=stored), override_settings(TIME_ZONE="Europe/London"):
                CompanyProfile.objects.update(timezone=stored)
                migration.keep_the_times_people_see(global_apps, None)
                self.assertEqual(CompanyProfile.load().timezone, after)

    def test_currency_is_three_letters(self):
        for bad in ("12!", "ID", "R\u00a3p"):
            self.assertContains(self.settings_form(currency=bad), "Use a 3-letter code", msg_prefix=bad)
        self.settings_form(currency="eur")
        self.assertEqual(CompanyProfile.load().currency, "EUR")

    def test_the_fiscal_year_can_be_set_in_settings_and_setup(self):
        for page, month in ((reverse("core:company_settings"), "4"), (reverse("core:setup"), "7")):
            self.assertContains(self.client.get(page), "Fiscal year starts in")
            self.client.post(page, {"name": "Acme", "currency": "USD", "timezone": "UTC", "fiscal_year_start_month": month, "modules_on": ["hrd"]})
            self.assertEqual(CompanyProfile.load().fiscal_year_start_month, int(month))

    def test_sales_and_demo_data_use_the_companys_day_too(self):
        customer = Customer.objects.create(name="Acme")
        with self.at(self.LATE):
            Lead.objects.create(first_name="Ann", last_name="Lee")
            rows = csv_rows(self.client.get(reverse("sales:lead_list"), {"export": "csv"}))
            self.assertEqual(rows[1][-1], "2027-01-01")
            self.client.post(reverse("sales:quote_create"), {
                "customer": customer.pk, "issue_date": "2027-01-01", "tax_rate": "0", "lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0",
            })
            self.assertTrue(Quote.objects.get().number.startswith("Q-2027-"))
            call_command("seed_demo", stdout=StringIO())
        from apps.hrd.models import JobOpening
        self.assertEqual(JobOpening.objects.first().opened_on, date(2026, 12, 11))  # 21 days before 1 January

    def test_no_code_asks_the_servers_clock_for_today(self):
        root = Path(django_settings.BASE_DIR) / "apps"
        guilty = [
            str(f.relative_to(root)) for f in root.rglob("*.py")
            if "migrations" not in f.parts and f.name not in ("tests.py", "clock.py")
            and re.search(r"date\.today|datetime\.now", f.read_text(encoding="utf-8"))
        ]
        self.assertEqual(guilty, [], "use timezone.localdate() instead")


class OddAddressTests(TestCase):
    """Whatever someone types in the address, no page crashes."""

    ODD = ["\u00b2", "\u0663", "9" * 30, "-1", "0", "abc", ""]  # a small 2, an Arabic 3, far too long, ...

    def test_no_page_crashes_on_an_odd_number(self):
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        for page, name in (
            ("core:setup", "step"), ("hrd:employee_list", "department"), ("hrd:attendance_day", "department"),
            ("hrd:attendance_month", "department"), ("hrd:position_options", "department"), ("hrd:employee_create", "user"),
            ("hrd:employee_create", "candidate"), ("hrd:payslip_attendance", "employee"), ("marketing:content_create", "campaign"),
            ("accounting:expense_list", "category"), ("accounting:expense_create", "order"), ("accounting:report", "year"),
            ("sales:contact_create", "customer"), ("sales:quote_create", "customer"),
        ):
            for odd in self.ODD:
                with self.subTest(page=page, name=name, odd=odd):
                    response = self.client.get(reverse(page), {name: odd, "month": "2026-12"})
                    self.assertEqual(response.status_code, 404 if name == "candidate" else 200)
        for odd in self.ODD:
            with self.subTest(form=odd):
                self.assertEqual(self.client.post(reverse("hrd:employee_create"), {"department": odd}).status_code, 200)

    def test_whole_number_is_the_only_reader(self):
        from .params import whole_number
        self.assertEqual([whole_number(t) for t in ("7", 7, "007", "9" * 18)], [7, 7, 7, int("9" * 18)])
        self.assertEqual({whole_number(t) for t in ("\u00b2", "\u0663", "9" * 19, "-1", "1.5", " ", "", None)}, {None})
        root = Path(django_settings.BASE_DIR) / "apps"
        guilty = [str(f.relative_to(root)) for f in root.rglob("*.py")
                  if f.name not in ("tests.py", "params.py") and ".isdigit()" in f.read_text(encoding="utf-8")]
        self.assertEqual(guilty, [], "use whole_number() instead")

    def test_there_is_no_empty_hrd_page(self):
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        self.assertEqual(self.client.get("/hrd/").status_code, 404)


class DemoOrderTests(TestCase):
    def test_demo_orders_are_added_once_and_get_the_rep_later(self):
        from apps.sales.models import Order
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(sorted(Order.objects.values_list("status", flat=True)), ["cancelled", "open", "open", "partly_delivered"])
        self.assertTrue(all(o.expected_date > timezone.localdate() for o in Order.objects.filter(status="open")))
        with override_settings(DEBUG=True):
            call_command("seed_demo", "--with-logins", stdout=StringIO())
        self.assertEqual(Order.objects.count(), 4)
        self.assertEqual(set(Order.objects.values_list("owner__username", flat=True)), {"rina.wulandari"})


# ---------------------------------------------------------------------------
# Roles page
# ---------------------------------------------------------------------------

from django.contrib.auth.models import Permission  # noqa: E402

from . import modules, role_keys, roles  # noqa: E402
from .management.commands.seed_roles import ROLES, keys_of  # noqa: E402
from .models import RoleStandard  # noqa: E402


class RoleKeysTests(TestCase):
    """The boxes on the Roles page are exactly the keys that do something."""

    def test_every_key_the_code_asks_for_has_a_box_and_every_box_does_something(self):
        names = "|".join(["core", *modules.MODULES])
        pattern = re.compile(rf"\b(?:{names})\.(?:view|add|change|delete|manage|approve|create|undo|correct)_\w+")
        used = set()
        for folder in ("apps", "templates"):
            for path in (django_settings.BASE_DIR / folder).rglob("*"):
                if path.suffix in (".py", ".html") and "migrations" not in path.parts and path.name not in ("tests.py", "seed_roles.py", "role_keys.py"):
                    used |= set(pattern.findall(path.read_text(encoding="utf-8")))
        self.assertEqual(used - role_keys.KEYS, set(), "Add these to ROWS in apps/core/role_keys.py")
        self.assertEqual(role_keys.KEYS - used, set(), "These boxes do nothing")

    def test_every_box_is_a_real_key_and_every_module_has_a_section(self):
        real = {f"{p.content_type.app_label}.{p.codename}" for p in Permission.objects.select_related("content_type")}
        self.assertEqual((role_keys.KEYS | set(role_keys.ACCESS_KEYS)) - real, set())
        self.assertEqual(set(role_keys.ROWS), set(modules.MODULES) | {"admin"})

    def test_saving_a_built_in_role_untouched_changes_nothing(self):
        for name, keys in ROLES.items():
            with self.subTest(role=name):
                self.assertEqual(role_keys.complete(set(keys) & role_keys.KEYS) - set(keys), set())

    def test_a_key_brings_what_it_needs(self):
        self.assertEqual(role_keys.complete({"sales.add_invoice"}),
                         {"sales.add_invoice", "sales.view_invoice", "sales.view_quote", "core.access_sales"})
        self.assertEqual(role_keys.complete({"hrd.change_candidate"}),
                         {"hrd.change_candidate", "hrd.view_candidate", "hrd.view_jobopening", "core.access_hrd"})
        self.assertEqual(role_keys.complete({"core.manage_users"}), {"core.manage_users"})
        self.assertEqual(role_keys.complete(set()), set())


class RolesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_roles", stdout=StringIO())
        cls.ann = User.objects.create_user("ann", password="x")
        cls.ann.groups.add(Group.objects.get(name="Super Admin"))

    def setUp(self):
        self.client.force_login(self.ann)

    def role(self, name):
        return Group.objects.get(name=name)

    def boxes(self, role):
        return keys_of(role) & role_keys.KEYS

    def save(self, role, keys, **extra):
        data = {"keys": sorted(keys), "seen": roles.version(keys_of(role)), **extra}
        return self.client.post(reverse("core:role_edit", args=[role.pk]), data, follow=True)

    def person(self, role, name="ben"):
        user = User.objects.create_user(name, password="x")
        user.groups.add(role)
        return user


class RoleEditorTests(RolesTestCase):
    def test_a_change_counts_at_the_next_click(self):
        rep = self.role("Sales Rep")
        ben = self.person(rep)
        self.save(rep, self.boxes(rep) - {k for k in role_keys.KEYS if "invoice" in k or "payment" in k} | {"sales.change_product"})
        self.client.force_login(ben)
        self.assertEqual(self.client.get(reverse("sales:invoice_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales:product_list")).status_code, 200)
        self.assertTrue(User.objects.get(pk=ben.pk).has_perm("sales.change_product"))

    def test_boxes_bring_view_and_the_page_says_so(self):
        role = roles.create_role("Counter")
        page = self.save(role, {"stock.correct_stock"})
        self.assertEqual(keys_of(role), {"stock.correct_stock", "stock.view_stockitem", "core.access_stock"})
        self.assertContains(page, "Also ticked, because the rest needs it: Products in stock: View.")
        self.save(role, set())
        self.assertEqual(keys_of(role), set())  # the module's own key goes too

    def test_keys_without_a_box_stay_and_cannot_be_sent(self):
        manager = self.role("Sales Manager")
        self.assertIn("sales.delete_customer", keys_of(manager))
        self.save(manager, self.boxes(manager) | {"auth.add_user", "sales.delete_invoice"})
        self.assertEqual(keys_of(manager), set(ROLES["Sales Manager"]))

    def test_pay_and_admin_must_be_confirmed(self):
        rep = self.role("Sales Rep")
        for key, words, reason in (("hrd.view_all_payslips", "see or change everyone&#x27;s pay", role_keys.PAY),
                                   ("core.manage_users", "manage every login and role", role_keys.ADMIN)):
            with self.subTest(key=key):
                page = self.save(rep, self.boxes(rep) | {key})
                self.assertContains(page, "Not saved yet")
                self.assertContains(page, words)
                self.assertContains(page, f'value="{key}" checked')  # the ticks are not lost
                self.assertNotIn(key, keys_of(rep))
                self.save(rep, self.boxes(rep) | {key}, confirm=reason)
                self.assertIn(key, keys_of(rep))
        self.assertContains(self.save(rep, self.boxes(rep) - {"sales.add_lead"}), "Role Sales Rep saved")  # it already had them

    def test_a_yes_to_pay_is_not_a_yes_to_admin(self):
        rep = self.role("Sales Rep")
        both = self.boxes(rep) | {"hrd.view_all_payslips", "core.manage_users"}
        self.assertContains(self.save(rep, both, confirm=role_keys.PAY), "Not saved yet")
        self.assertEqual(keys_of(rep), set(ROLES["Sales Rep"]))
        self.save(rep, both, confirm=[role_keys.PAY, role_keys.ADMIN])
        self.assertLessEqual(both, keys_of(rep))

    def test_two_admins_do_not_overwrite_each_other(self):
        rep = self.role("Sales Rep")
        seen = roles.version(keys_of(rep))
        self.save(rep, self.boxes(rep) - {"sales.add_lead"})
        page = self.client.post(reverse("core:role_edit", args=[rep.pk]), {"keys": ["sales.view_lead"], "seen": seen}, follow=True)
        self.assertContains(page, "Someone else changed this role")
        self.assertIn("sales.view_customer", keys_of(rep))

    def test_you_cannot_take_your_own_admin_key(self):
        admin = self.role("Super Admin")
        User.objects.create_superuser("root", password="x")  # even with another admin around
        page = self.save(admin, self.boxes(admin) - {"core.manage_users", "sales.add_lead"})
        self.assertContains(page, "You would no longer be able to manage users yourself")
        self.assertEqual(keys_of(admin), set(ROLES["Super Admin"]))  # nothing of it was saved

    def test_going_back_to_the_standard_cannot_lock_you_out_either(self):
        hr = self.role("HR Manager")
        self.save(hr, self.boxes(hr) | {"core.manage_users"}, confirm=role_keys.ADMIN)
        ben = self.person(hr)
        self.client.force_login(ben)
        self.client.post(reverse("core:role_reset", args=[hr.pk]))
        self.assertIn("core.manage_users", keys_of(hr))
        self.client.force_login(self.ann)
        self.client.post(reverse("core:role_reset", args=[hr.pk]))
        self.assertEqual(keys_of(hr), set(ROLES["HR Manager"]))

    def test_changes_are_in_the_audit_log(self):
        rep = self.role("Sales Rep")
        AuditLog.objects.all().delete()
        self.save(rep, self.boxes(rep) - {"sales.add_lead"} | {"marketing.view_campaign"})
        logs = AuditLog.objects.filter(model_name="Group", object_repr="Sales Rep", user=self.ann)
        changes = {field: pair for log in logs for field, pair in log.changes.items()}
        self.assertEqual(changes["may no longer"], ["Leads: Add", ""])
        self.assertIn("Campaigns: View", changes["may now"][1])

    def test_only_admins_reach_the_roles(self):
        self.client.force_login(self.person(self.role("HR Manager")))
        pk = self.role("Employee").pk
        for page in ("role_list", "role_create"):
            self.assertEqual(self.client.get(reverse(f"core:{page}")).status_code, 403)
        for page in ("role_edit", "role_rename", "role_reset", "role_delete"):
            self.assertEqual(self.client.post(reverse(f"core:{page}", args=[pk])).status_code, 403)
        self.client.force_login(self.ann)
        for page in ("role_rename", "role_reset", "role_delete"):
            self.assertEqual(self.client.get(reverse(f"core:{page}", args=[pk])).status_code, 405)

    def test_the_list_marks_what_matters(self):
        rep = self.role("Sales Rep")
        roles.create_role("Counter")
        self.save(rep, self.boxes(rep) - {"sales.add_lead"})
        for name in ("ben", "cat"):
            self.person(self.role("Buyer"), name)
        page = self.client.get(reverse("core:role_list"))
        self.assertContains(page, '<td class="p-3 text-right">2</td>', html=True)
        rows = {row["role"].name: row for row in page.context["rows"]}
        self.assertEqual({n for n, r in rows.items() if r["changed"]}, {"Sales Rep"})
        self.assertEqual({n for n, r in rows.items() if r["own"]}, {"Counter"})
        self.assertEqual({n for n, r in rows.items() if r["admin"]}, {"Super Admin"})
        self.assertEqual({n for n, r in rows.items() if r["pay"]}, {"Super Admin", "HR Manager"})
        self.assertContains(self.client.get(reverse("core:role_edit", args=[rep.pk])), "May not: Leads: Add")


class OwnRoleTests(RolesTestCase):
    def test_make_a_copy_then_rename_and_delete_it(self):
        self.client.post(reverse("core:role_create"), {"name": "Junior Rep", "copy_from": self.role("Sales Rep").pk})
        junior = self.role("Junior Rep")
        self.assertEqual(keys_of(junior), set(ROLES["Sales Rep"]))
        self.client.post(reverse("core:role_rename", args=[junior.pk]), {"name": "Trainee"})
        junior.refresh_from_db()
        self.assertEqual(junior.name, "Trainee")
        ben = self.person(junior)
        page = self.client.post(reverse("core:role_delete", args=[junior.pk]), follow=True)
        self.assertContains(page, "1 login has this role")
        ben.groups.clear()
        self.client.post(reverse("core:role_delete", args=[junior.pk]))
        self.assertFalse(Group.objects.filter(pk=junior.pk).exists())

    def test_names_are_unique_and_built_in_names_stay_taken(self):
        self.role("Buyer").delete()
        for name in ("sales rep", "BUYER"):
            self.assertContains(self.client.post(reverse("core:role_create"), {"name": name}), "already a role with this name")
        mine = roles.create_role("Mine")
        self.assertContains(self.client.post(reverse("core:role_create"), {"name": "MINE"}), "already a role with this name")
        self.client.post(reverse("core:role_rename", args=[mine.pk]), {"name": "finance"})
        mine.refresh_from_db()
        self.assertEqual(mine.name, "Mine")

    def test_your_own_role_has_no_standard(self):
        mine = roles.create_role("Mine", self.role("Buyer"))
        page = self.client.post(reverse("core:role_reset", args=[mine.pk]), follow=True)
        self.assertContains(page, "no standard to go back to")
        self.assertEqual(keys_of(mine), set(ROLES["Buyer"]))

    def test_built_in_roles_keep_their_name_and_stay(self):
        role = self.role("Employee")  # nobody has it
        self.client.post(reverse("core:role_rename", args=[role.pk]), {"name": "Staff"})
        self.client.post(reverse("core:role_delete", args=[role.pk]))
        self.assertTrue(Group.objects.filter(pk=role.pk, name="Employee").exists())


class SeedRolesKeepsChangesTests(RolesTestCase):
    def seed(self, *args, **new_lists):
        out = StringIO()
        with mock.patch.dict("apps.core.management.commands.seed_roles.ROLES", {k.replace("_", " "): v for k, v in new_lists.items()}):
            call_command("seed_roles", *args, stdout=out)
        return out.getvalue()

    def test_an_update_brings_new_keys_and_keeps_your_changes(self):
        rep = self.role("Sales Rep")
        self.save(rep, self.boxes(rep) - {"sales.add_lead"} | {"marketing.view_campaign"})
        mine = keys_of(rep)
        self.assertIn("Sales Rep: updated, your changes kept", self.seed())
        self.assertEqual(keys_of(rep), mine)
        # The next version of the template gives one key more and one less.
        newer = [k for k in ROLES["Sales Rep"] if k != "stock.view_stockmovement"] + ["accounting.view_report"]
        self.seed(Sales_Rep=newer)
        self.assertEqual(keys_of(rep), mine - {"stock.view_stockmovement"} | {"accounting.view_report"})

    def test_a_role_changed_before_seed_roles_noted_the_standard_is_kept_too(self):
        RoleStandard.objects.all().delete()  # an install that was just updated
        rep = self.role("Sales Rep")
        self.save(rep, self.boxes(rep) - {"sales.add_lead"})
        self.seed()
        self.assertNotIn("sales.add_lead", keys_of(rep))

    def test_reset_puts_everything_back(self):
        rep = self.role("Sales Rep")
        self.save(rep, {"sales.view_lead"})
        self.seed("--reset")
        self.assertEqual(keys_of(rep), set(ROLES["Sales Rep"]))

    def test_your_own_role_is_never_touched(self):
        mine = roles.create_role("Driver")  # a later version of the template brings a role with the same name
        self.assertIn("Driver: skipped", self.seed(Driver=["core.manage_users"]))
        self.seed("--reset", Driver=["core.manage_users"])
        self.assertEqual(keys_of(mine), set())


class DashboardCardTests(RolesTestCase):
    """With roles of your own, any mix is possible: a card leads to a page that person may open, or is not there."""

    def cards(self, *keys):
        role = roles.create_role(f"Mix {Group.objects.count()}")
        role.permissions.set([roles.find_key(key, role.name) for key in role_keys.complete(keys)])
        self.client.force_login(self.person(role, name=f"p{role.pk}"))
        return self.client.get(reverse("core:dashboard"))

    def test_every_single_key_gives_a_card_that_opens(self):
        for key in sorted(role_keys.KEYS - {"core.manage_users"}):
            with self.subTest(key=key):
                page = self.cards(key)
                module = key.split(".")[0]
                self.assertIn(module, page.context["cards"])
                url = reverse(page.context["cards"][module])
                self.assertContains(page, f'href="{url}"')
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_card_shows_no_figures_you_may_not_see(self):
        self.assertContains(self.cards("accounting.view_expense"), "to pay")
        self.assertNotContains(self.cards("accounting.view_expensecategory"), "to pay")
        self.assertNotContains(self.cards("stock.view_stockmovement"), "counted")
        self.assertNotContains(self.cards("purchasing.view_supplier"), "on the way")
        self.assertNotContains(self.cards("sales.view_order"), "active customers")

    def test_nothing_to_open_says_so(self):
        self.assertContains(self.cards(), "There is no module for you here")
        CompanyProfile.objects.update_or_create(pk=1, defaults={"modules_off": ["marketing"]})
        self.assertContains(self.cards("marketing.view_campaign"), "There is no module for you here")


from datetime import timedelta  # noqa: E402

from . import access  # noqa: E402
from .models import ExtraAccess  # noqa: E402
from .notifications import people_with  # noqa: E402


class ExtraAccessTests(RolesTestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.ben = self.person(self.role("Employee"))

    def give(self, *keys, person=None, start=0, days=7, **extra):
        data = {"keys": keys, "reason": "Covers for Sari", "starts_on": self.today + timedelta(days=start),
                "ends_on": self.today + timedelta(days=days), **extra}
        return self.client.post(reverse("core:access_give", args=[(person or self.ben).pk]), data, follow=True)

    def may(self, key="sales.view_product", person=None):
        return User.objects.get(pk=(person or self.ben).pk).has_perm(key)

    def on_day(self, days):
        return mock.patch("django.utils.timezone.localdate", return_value=self.today + timedelta(days=days))

    def test_it_counts_from_the_first_to_the_last_day_and_no_longer(self):
        self.give("sales.view_product", start=2, days=4)
        for day, expected in ((0, False), (1, False), (2, True), (4, True), (5, False)):
            with self.subTest(day=day), self.on_day(day):
                self.assertEqual(self.may(), expected)
                self.assertEqual(self.ben in people_with("sales.view_product"), expected)
                self.assertEqual(self.ben in people_with("core.access_sales"), expected)

    def test_pages_open_and_the_role_stays_as_it_is(self):
        self.give("sales.change_product")
        self.assertEqual(keys_of(self.role("Employee")), set())
        self.client.force_login(self.ben)
        self.assertEqual(self.client.get(reverse("sales:product_list")).status_code, 200)  # View came along
        self.assertEqual(self.client.get(reverse("sales:customer_list")).status_code, 403)
        self.assertContains(self.client.get(reverse("core:dashboard")), reverse("sales:product_list"))
        cat = self.person(self.role("Employee"), "cat")
        self.assertFalse(self.may(person=cat))

    def test_stop_now_ends_it_at_once_and_only_once(self):
        self.give("sales.view_product")
        extra = ExtraAccess.objects.get()
        stop = reverse("core:access_stop", args=[extra.pk])
        self.assertEqual(self.client.get(stop).status_code, 405)
        self.client.post(stop)
        extra.refresh_from_db()
        self.assertEqual(extra.stopped_by, self.ann)
        self.assertFalse(self.may())
        self.assertNotIn(self.ben, people_with("sales.view_product"))
        self.assertContains(self.client.post(stop, follow=True), "has already ended")

    def test_what_is_refused(self):
        for problem, call in {
            "cannot be given for a while": lambda: self.give("core.manage_users", confirm=role_keys.ADMIN),
            "Tick at least one thing": lambda: self.give(),
            "cannot start in the past": lambda: self.give("sales.view_product", start=-1),
            "last day is before the first": lambda: self.give("sales.view_product", start=3, days=2),
            "A year is the longest": lambda: self.give("sales.view_product", days=366),
            "This field is required": lambda: self.give("sales.view_product", reason=" "),
        }.items():
            with self.subTest(problem=problem):
                self.assertContains(call(), problem)
                self.assertFalse(ExtraAccess.objects.exists())
        self.give("sales.view_product", days=365)
        self.assertContains(self.give("sales.view_product"), "Tick at least one thing")  # they may already

    def test_a_reason_is_needed_however_it_is_given(self):
        with self.assertRaisesMessage(roles.RoleRefused, "Say why"):
            access.give(self.ben.pk, {"sales.view_product"}, reason=" ", starts_on=self.today, ends_on=self.today, by=self.ann)

    def test_what_is_over_cannot_be_stopped(self):
        self.give("sales.view_product", days=2)
        extra = ExtraAccess.objects.get()
        with self.on_day(3), self.assertRaisesMessage(roles.RoleRefused, "already ended"):
            access.stop(extra.pk, by=self.ann)
        with self.on_day(2):
            access.stop(extra.pk, by=self.ann)

    def test_not_for_superusers_or_disabled_logins(self):
        root = User.objects.create_superuser("root", password="x")
        self.assertContains(self.give("sales.view_product", person=root), "already do everything")
        self.give("sales.view_product")
        User.objects.filter(pk=self.ben.pk).update(is_active=False)
        self.assertFalse(self.may())
        self.assertNotIn(self.ben, people_with("sales.view_product"))
        self.assertContains(self.give("sales.view_quote"), "login is disabled")

    def test_pay_must_be_confirmed(self):
        page = self.give("hrd.view_all_payslips")
        self.assertContains(page, "Not saved yet")
        self.assertContains(page, "Covers for Sari")  # nothing typed is lost
        self.assertFalse(self.may("hrd.view_all_payslips"))
        self.give("hrd.view_all_payslips", confirm=role_keys.PAY)
        self.assertTrue(self.may("hrd.view_all_payslips"))

    def test_boxes_can_start_as_a_role_and_show_what_the_person_has(self):
        page = self.client.get(reverse("core:access_give", args=[self.ben.pk]), {"role": self.role("Buyer").pk})
        self.assertContains(page, 'value="purchasing.add_supplier" checked>')
        self.assertNotContains(page, "core.manage_users")
        rep = self.person(self.role("Sales Rep"), "rep")
        page = self.client.get(reverse("core:access_give", args=[rep.pk]))
        self.assertContains(page, 'value="sales.view_quote" checked disabled>')
        self.assertContains(page, 'value="purchasing.add_supplier">')

    def test_the_person_is_told_and_admins_see_it(self):
        self.give("sales.view_product")
        self.assertTrue(self.ben.notifications.filter(text__startswith="You have extra access until").exists())
        self.assertContains(self.client.get(reverse("core:user_list")), "Extra until")
        page = self.client.get(reverse("core:user_edit", args=[self.ben.pk]))
        self.assertContains(page, "Price list: View")
        self.assertContains(page, "Stop now")
        self.client.post(reverse("core:access_stop", args=[ExtraAccess.objects.get().pk]))
        self.assertTrue(self.ben.notifications.filter(text="Your extra access has ended.").exists())
        self.assertNotContains(self.client.get(reverse("core:user_list")), "Extra until")

    def test_it_is_in_the_audit_log(self):
        self.give("sales.view_product")
        logs = AuditLog.objects.filter(model_name="ExtraAccess", user=self.ann)
        self.assertTrue(any("Price list: View" in log.changes.get("may now", ["", ""])[1] for log in logs))

    def test_only_admins_give_or_stop_it(self):
        self.give("sales.view_product")
        extra = ExtraAccess.objects.get()
        self.client.force_login(self.person(self.role("HR Manager"), "hr"))
        self.assertEqual(self.client.get(reverse("core:access_give", args=[self.ben.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("core:access_stop", args=[extra.pk])).status_code, 403)

    def test_dropdowns_offer_the_person_too(self):
        from apps.marketing.forms import marketing_people
        from apps.sales.forms import owner_choices

        self.assertNotIn(self.ben, owner_choices())
        self.give("sales.view_customer", "marketing.view_campaign")
        self.assertIn(self.ben, owner_choices())
        self.assertIn(self.ben, marketing_people())


# ---------------------------------------------------------------------------
# On a server
# ---------------------------------------------------------------------------

import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402

import make_env  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.test import TransactionTestCase, skipUnlessDBFeature  # noqa: E402

from apps.hrd.models import Candidate, Department, Employee, JobOpening, Payslip, Position  # noqa: E402
from apps.marketing.models import Campaign  # noqa: E402
from apps.sales.models import QuoteLine  # noqa: E402


class ServerSettingsTests(TestCase):
    """settings.py reads the environment once, at the start, so each check starts a fresh Python."""

    GOOD = {"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "k" * 60, "DJANGO_ALLOWED_HOSTS": "erp.example.com"}

    def load(self, **environment):
        names = ["DEBUG", "SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_HSTS_SECONDS", "SECURE_PROXY_SSL_HEADER", "ALLOWED_HOSTS"]
        code = f"import json, config.settings as s; print(json.dumps({{n: getattr(s, n, None) for n in {names}}}))"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_") and k != "DATABASE_URL"}
        return subprocess.run([sys.executable, "-c", code], env={**clean, **environment}, cwd=django_settings.BASE_DIR, capture_output=True, text=True)

    def test_a_server_does_not_start_with_a_known_key_or_without_its_address(self):
        for change, words in (
            ({"DJANGO_SECRET_KEY": ""}, "DJANGO_SECRET_KEY"),
            ({"DJANGO_SECRET_KEY": "dev-only-insecure-key-change-me" * 2}, "DJANGO_SECRET_KEY"),
            ({"DJANGO_SECRET_KEY": "short"}, "DJANGO_SECRET_KEY"),
            ({"DJANGO_ALLOWED_HOSTS": " , "}, "DJANGO_ALLOWED_HOSTS"),
        ):
            with self.subTest(change=change):
                result = self.load(**{**self.GOOD, **change})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"ImproperlyConfigured: Set {words}", result.stderr)

    def test_a_server_uses_https_unless_told_otherwise(self):
        secure = json.loads(self.load(**self.GOOD).stdout)
        self.assertEqual([secure[n] for n in ("DEBUG", "SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE")], [False, True, True, True])
        self.assertGreater(secure["SECURE_HSTS_SECONDS"], 0)
        self.assertIsNone(secure["SECURE_PROXY_SSL_HEADER"])  # without a proxy, visitors could fake this header
        self.assertIsNotNone(json.loads(self.load(**self.GOOD, DJANGO_BEHIND_PROXY="1").stdout)["SECURE_PROXY_SSL_HEADER"])
        self.assertIsNone(json.loads(self.load(**self.GOOD, DJANGO_HTTPS="0").stdout)["SECURE_SSL_REDIRECT"])

    def test_reset_links_never_end_up_in_the_log(self):
        code = "import config.settings as s; print(s.MAILERS['default']['BACKEND'].split('.')[-2], s.MAILERS['default'].get('OPTIONS', {}).get('host'))"
        for extra, expected in (({}, "dummy None"), ({"DJANGO_EMAIL_HOST": "mail.example.com"}, "smtp mail.example.com")):
            result = subprocess.run([sys.executable, "-c", code], env={**os.environ, **self.GOOD, **extra}, cwd=django_settings.BASE_DIR, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), expected)

    def test_a_demo_has_a_file_of_its_own(self):
        code = "import config.settings as s; print(s.DATABASES['default']['NAME'].name)"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_") and k != "DATABASE_URL"}
        for extra, expected in (({}, "db.sqlite3"), ({"DJANGO_DEMO": "1"}, "demo.sqlite3")):
            result = subprocess.run([sys.executable, "-c", code], env={**clean, **extra}, cwd=django_settings.BASE_DIR, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), expected)

    def test_your_own_computer_needs_no_settings(self):
        local = json.loads(self.load().stdout)
        self.assertTrue(local["DEBUG"])
        self.assertIsNone(local["SECURE_SSL_REDIRECT"])


class MakeEnvTests(TestCase):
    def write(self, *arguments):
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            with mock.patch("builtins.print"):
                self.assertEqual(make_env.main(arguments, env), 0)
                first = env.read_text()
                self.assertIn("already there", make_env.main(["other.example.com"], env))
            self.assertEqual(env.read_text(), first)  # the database keeps its first password, so never a new one
        return dict(line.split("=", 1) for line in first.splitlines() if not line.startswith("#"))

    def test_every_env_has_its_own_secrets_and_is_never_overwritten(self):
        one, two = self.write(), self.write()
        for name in ("DJANGO_SECRET_KEY", "POSTGRES_PASSWORD"):
            self.assertNotEqual(one[name], two[name])
        self.assertGreaterEqual(len(one["DJANGO_SECRET_KEY"]), 50)
        self.assertEqual((one["DJANGO_HTTPS"], "COMPOSE_PROFILES" in one, "DJANGO_DEMO" in one), ("0", False, False))
        both = self.write("erp.example.com", "--demo")
        self.assertEqual((both["DJANGO_DEMO"], both["COMPOSE_PROFILES"], both["DOMAIN"]), ("1", "https,demo", "erp.example.com"))

    def test_with_a_domain_it_is_https_behind_the_proxy(self):
        env = self.write("ERP.example.com")
        self.assertEqual((env["DJANGO_ALLOWED_HOSTS"], env["DOMAIN"]), ("erp.example.com",) * 2)
        self.assertEqual((env["DJANGO_HTTPS"], env["DJANGO_BEHIND_PROXY"], env["COMPOSE_PROFILES"]), ("1", "1", "https"))

    def test_not_a_domain(self):
        for wrong in ("https://erp.example.com", "localhost", "a.b\nDJANGO_DEBUG=1"):
            self.assertIn("is not a domain", make_env.main([wrong], Path("never-written")))
        self.assertFalse(Path("never-written").exists())


@skipUnlessDBFeature("has_select_for_update")
class TwoPeopleAtOnceTests(TransactionTestCase):
    """Someone saves an edit page while someone else changes the status of the same record.
    SQLite has no row locks, so this only runs on PostgreSQL (GitHub Actions does that)."""

    def setUp(self):
        User.objects.create_superuser("root", password="x")
        self.client.login(username="root", password="x")

    def as_posted(self, page):
        """What the browser would send back when you press Save without changing anything."""
        forms = [page.context["form"]]
        if "formset" in page.context:
            forms += [page.context["formset"].management_form, *page.context["formset"].forms]
        values = {box.html_name: box.value() for form in forms for box in form}
        return {name: value for name, value in values.items() if value is not None and value is not False}

    def check(self, page, record, field, value):
        url = reverse(page, args=[record.pk])
        data = self.as_posted(self.client.get(url))
        answers = []

        def save_the_page():
            try:
                answers.append(self.client.post(url, data).status_code)
            finally:
                connection.close()

        other = threading.Thread(target=save_the_page)
        with transaction.atomic():
            mine = type(record).objects.select_for_update().get(pk=record.pk)
            other.start()
            other.join(0.7)
            self.assertTrue(other.is_alive(), "The edit page did not wait for the lock.")
            setattr(mine, field, value)
            mine.save(update_fields=[field])
        other.join(10)
        self.assertEqual(answers, [302])  # saved or refused, but not an error page
        record.refresh_from_db()
        self.assertEqual(getattr(record, field), value)

    def test_sales_pages(self):
        customer = Customer.objects.create(name="Acme")
        quote = Quote.objects.create(customer=customer)
        QuoteLine.objects.create(quote=quote, description="Work", quantity=1, unit_price=100)
        self.check("sales:quote_edit", quote, "status", "sent")
        self.check("sales:lead_edit", Lead.objects.create(first_name="Ann", last_name="Lee"), "status", "converted")
        self.check("sales:opportunity_edit", Opportunity.objects.create(title="Deal", customer=customer), "stage", "won")

    def test_a_link_that_was_switched_off_stays_off(self):
        campaign = Campaign.objects.create(name="Spring", start_date=date(2026, 3, 1))
        self.check("marketing:campaign_edit", campaign, "capture_token", "a-brand-new-link")

    def test_hr_pages(self):
        position = Position.objects.create(title="Clerk", department=Department.objects.create(name="Office"))
        ann = Employee.objects.create(employee_number="E1", first_name="Ann", last_name="Lee", email="ann@example.com", hire_date=date(2026, 1, 1),
                                      department=position.department, position=position)
        self.check("hrd:payslip_edit", Payslip.objects.create(employee=ann, month=date(2026, 11, 1), base_salary=1000), "status", "published")
        candidate = Candidate.objects.create(opening=JobOpening.objects.create(position=position), first_name="Bo", last_name="Li", email="bo@example.com")
        self.check("hrd:candidate_edit", candidate, "stage", "interview")


from zoneinfo import ZoneInfo  # noqa: E402

from apps.accounting.models import ExpenseCategory  # noqa: E402

from . import demo  # noqa: E402
from .management.commands.reset_demo import seconds_until_night  # noqa: E402


class DemoSafetyTests(TestCase):
    """The reset deletes everything, so it must never run on a database with real data."""

    def setUp(self):
        self.real = User.objects.create_superuser("owner", password="x")
        Customer.objects.create(name="Real customer")

    def assertNothingLost(self):
        self.assertTrue(User.objects.filter(pk=self.real.pk).exists())
        self.assertTrue(Customer.objects.filter(name="Real customer").exists())
        self.assertFalse(CompanyProfile.load().is_demo)

    def test_real_data_is_refused_with_the_switch_on_or_off(self):
        for switch, words in ((False, "DJANGO_DEMO is not 1"), (True, "not a demo, so nothing was deleted")):
            with self.subTest(switch=switch), override_settings(DEMO=switch):
                with self.assertRaisesMessage(CommandError, words):
                    call_command("reset_demo", stdout=StringIO())
                self.assertNothingLost()

    def test_a_marked_database_is_safe_while_the_switch_is_off(self):
        CompanyProfile.objects.update_or_create(pk=1, defaults={"is_demo": True})
        with self.assertRaises(CommandError):
            call_command("reset_demo", stdout=StringIO())
        self.assertTrue(User.objects.filter(pk=self.real.pk).exists())

    def test_the_first_start_leaves_data_alone(self):
        with override_settings(DEMO=True):
            out = StringIO()
            call_command("reset_demo", "--first-time", stdout=out)
        self.assertIn("There is data already", out.getvalue())
        self.assertNothingLost()

    def test_one_record_or_one_login_is_enough_to_count_as_real(self):
        User.objects.all().delete()
        self.assertFalse(demo.is_empty())
        Customer.objects.all().delete()
        self.assertTrue(demo.is_empty())  # the first expense categories don't count
        User.objects.create_user("someone")
        self.assertFalse(demo.is_empty())

    def test_with_only_the_switch_on_a_real_company_works_as_always(self):
        with override_settings(DEMO=True):
            page = self.client.get(reverse("login"))
            self.assertContains(page, 'name="password"')
            self.assertNotContains(page, "Look around")
            Group.objects.get_or_create(name="HR Manager")
            User.objects.create_user("siti.rahma")  # even when a real employee has the name of a demo person
            for name in ("owner", "siti.rahma"):
                self.assertEqual(self.client.post(reverse("core:demo_login"), {"username": name}).status_code, 404)
            self.client.force_login(self.real)
            self.assertEqual(self.client.get(reverse("password_change")).status_code, 200)
            self.assertNotContains(self.client.get(reverse("core:dashboard")), "starts fresh every night")

    def test_there_is_no_demo_login_without_the_switch(self):
        CompanyProfile.objects.update_or_create(pk=1, defaults={"is_demo": True})
        User.objects.create_user("siti.rahma")
        Group.objects.get_or_create(name="HR Manager")
        self.assertEqual(self.client.post(reverse("core:demo_login"), {"username": "siti.rahma"}).status_code, 404)

    def test_the_next_night(self):
        zone = ZoneInfo("Asia/Jakarta")
        for hour, minute, expected in ((2, 30, 1800), (3, 0, 24 * 3600), (15, 0, 12 * 3600)):
            self.assertEqual(seconds_until_night(datetime(2026, 12, 28, hour, minute, tzinfo=zone)), expected)
        # The night the clock goes forward in Amsterdam is an hour shorter.
        self.assertEqual(seconds_until_night(datetime(2026, 3, 28, 4, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))), 22 * 3600)

    def test_every_button_has_a_role_and_a_description(self):
        self.assertEqual({v["role"] for v in demo.visitors()}, set(demo.ABOUT))
        self.assertLessEqual(set(demo.ABOUT), set(ROLES) - {"Super Admin"})


@override_settings(DEMO=True)
class DemoTests(TransactionTestCase):
    """Not a TestCase: emptying tables needs a real transaction of its own."""

    def setUp(self):
        User.objects.all().delete()
        call_command("reset_demo", "--first-time", stdout=StringIO())

    def enter(self, username):
        # Like a browser sends a normal form. (The test client's own default is the upload format, which a demo refuses.)
        return self.client.post(reverse("core:demo_login"), f"username={username}", content_type="application/x-www-form-urlencoded")

    def test_a_visit(self):
        page = self.client.get(reverse("login"))
        for visitor in demo.visitors():
            self.assertContains(page, visitor["role"])
        self.assertNotContains(page, 'name="password"')
        for visitor in demo.visitors():
            with self.subTest(role=visitor["role"]):
                self.assertRedirects(self.enter(visitor["username"]), reverse("core:dashboard"))
                home = self.client.get(reverse("core:dashboard"))
                self.assertContains(home, visitor["username"])
                self.assertContains(home, "starts fresh every night")
                self.assertTrue(home.context["cards"])
                self.assertEqual(self.client.get(reverse("core:user_list")).status_code, 403)
        User.objects.create_user("stranger")
        for wrong in ("", "nobody", "stranger", "andi.pratama"):  # andi works there, but has no login
            self.assertEqual(self.enter(wrong).status_code, 404)

        # Nobody can manage logins or roles, and no login has a password to guess.
        self.assertFalse(Permission.objects.filter(codename__in=("manage_users", "create_employee_login"), group__isnull=False).exists())
        self.assertFalse(User.objects.filter(is_superuser=True).exists())
        self.assertFalse(any(user.has_usable_password() for user in User.objects.all()))

        # Closed doors.
        self.enter("siti.rahma")
        before = Employee.objects.count()
        csv = "x".encode()
        from django.core.files.uploadedfile import SimpleUploadedFile

        for response in (
            self.client.post(reverse("core:csv_import", args=["employees"]), {"file": SimpleUploadedFile("a.csv", csv)}),
            self.client.get(reverse("password_change")), self.client.get(reverse("password_reset")), self.client.get("/admin/login/"),
        ):
            self.assertRedirects(response, reverse("core:dashboard"))
        self.assertEqual(Employee.objects.count(), before)
        self.assertNotContains(self.client.get(reverse("hrd:employee_detail", args=[Employee.objects.first().pk])), 'type="file"')

        # What a visitor breaks is right again for the next one.
        rina = User.objects.get(username="rina.wulandari")
        User.objects.filter(pk=rina.pk).update(is_active=False)
        rina.groups.set([Group.objects.get(name="Employee")])
        self.enter("rina.wulandari")
        self.assertEqual(self.client.get(reverse("sales:customer_list")).status_code, 200)

    def test_a_night(self):
        Customer.objects.create(name="Left by a visitor")
        Customer.objects.filter(name="Demo Kopi Group").update(name="Changed")
        self.enter("agus.wijaya")
        roles.create_role("Left behind")
        call_command("reset_demo", stdout=StringIO())
        self.assertFalse(Customer.objects.filter(name__in=("Left by a visitor", "Changed")).exists())
        self.assertTrue(Customer.objects.filter(name="Demo Kopi Group").exists())
        self.assertFalse(Group.objects.filter(name="Left behind").exists())
        self.assertTrue(CompanyProfile.load().is_demo)
        self.assertTrue(ExpenseCategory.objects.filter(name="Travel").exists())
        self.assertRedirects(self.client.get(reverse("core:dashboard")), f"{reverse('login')}?next=/")  # everyone starts at the buttons
        # A restart of the server does not reset it again.
        Customer.objects.create(name="Today")
        call_command("reset_demo", "--first-time", stdout=StringIO())
        self.assertTrue(Customer.objects.filter(name="Today").exists())

    def test_when_something_fails_the_old_demo_stays(self):
        people = User.objects.count()
        with mock.patch("apps.core.demo.call_command", side_effect=RuntimeError("no luck")):
            with self.assertRaises(RuntimeError):
                demo.start_fresh()
        self.assertEqual(User.objects.count(), people)
        self.assertTrue(CompanyProfile.load().is_demo)


from django.conf import settings as project_settings  # noqa: E402

from .branding import contrast_with_white  # noqa: E402


class DesignTests(TestCase):
    """What DESIGN.md promises and a computer can check."""

    def person(self, role):
        call_command("seed_roles", stdout=StringIO())
        user = User.objects.create_user(role.replace(" ", ""), password="x")
        user.groups.add(Group.objects.get(name=role))
        self.client.force_login(user)
        return user

    def tabs(self, name="core:dashboard", *args):
        page = self.client.get(reverse(name, args=args))
        return page, [tab["label"] for tab in page.context["tabs"]()], page.context["tabs_here"]()

    def test_everyone_gets_the_tabs_of_their_own_modules(self):
        self.person("Sales Rep")
        self.assertEqual(self.tabs()[1:], (["Home", "Me", "Sales", "Stock"], "home"))
        self.person("Employee")
        self.assertEqual(self.tabs()[1:], (["Home", "Me"], "home"))
        self.person("Super Admin")
        self.assertEqual(self.tabs()[1], ["Home", "Me", "HRD", "Sales", "Marketing", "Stock", "Purchasing", "Accounting", "Admin"])
        CompanyProfile.objects.update_or_create(pk=1, defaults={"modules_off": ["hrd"]})
        self.assertNotIn("Me", self.tabs()[1])

    def test_the_open_tab_and_page_are_marked(self):
        self.person("Super Admin")
        for name, tab, link in (
            ("hrd:employee_list", "hrd", "Employees"), ("hrd:my_leave", "me", "My leave"), ("sales:quote_create", "sales", "Quotes"),
            ("core:role_list", "admin", "Roles"), ("purchasing:supplier_list", "purchasing", "Suppliers"),
        ):
            with self.subTest(page=name):
                page, _labels, here = self.tabs(name)
                self.assertEqual(here, tab)
                self.assertContains(page, ' aria-current="page"', count=1)
                self.assertRegex(page.content.decode(), rf'aria-current="page">{link}<')

    def test_a_payslip_of_your_own_is_under_me_for_people_without_hr_rights(self):
        from datetime import date

        from apps.hrd.models import Payslip
        user = self.person("Employee")
        dept = Department.objects.create(name="D")
        worker = Employee.objects.create(
            employee_number="E1", first_name="A", last_name="B", email="a@x.com", department=dept, user=user,
            position=Position.objects.create(title="P", department=dept), hire_date=date(2024, 1, 1),
        )
        slip = Payslip.objects.create(employee=worker, month=date(2026, 11, 1), base_salary=1, status="published")
        self.assertEqual(self.tabs("hrd:payslip_detail", slip.pk)[2], "me")

    @override_settings(DEBUG=True)
    def test_each_line_that_needs_attention_leads_to_exactly_those_records(self):
        from datetime import date

        from apps.hrd.models import Payslip
        run_seed_demo("--with-logins")
        Payslip.objects.create(employee=Employee.objects.first(), month=date(2020, 1, 1), base_salary=1)  # a forgotten draft
        self.client.force_login(User.objects.create_superuser("boss"))
        todo = {line["text"]: line for line in self.client.get(reverse("core:dashboard")).context["todo"]}
        self.assertEqual(len(todo), 7)
        lists = {"overdue invoice": "invoices", "overdue bill to pay": "page", "late delivery from a supplier": "page",
                 "products low or out of stock": "page", "leave requests to decide on": "pending", "draft payslips to publish": "slips", "orders to deliver": "page"}
        for text, name in lists.items():
            with self.subTest(line=text):
                page = self.client.get(todo[text]["url"])
                self.assertEqual(len(page.context[name]), todo[text]["count"])
        late = [line["late"] for line in todo.values()]
        self.assertEqual(late, [True] * 4 + [False] * 3)  # late things first

    def test_your_own_leave_request_is_not_on_your_list(self):
        from datetime import date
        user = self.person("HR Manager")
        dept = Department.objects.create(name="D")
        me = Employee.objects.create(
            employee_number="E1", first_name="A", last_name="B", email="a@x.com", department=dept, user=user,
            position=Position.objects.create(title="P", department=dept), hire_date=date(2024, 1, 1),
        )
        LeaveRequest.objects.create(employee=me, leave_type=LeaveType.objects.create(name="Annual"), start_date=date(2026, 5, 1), end_date=date(2026, 5, 1))
        self.assertEqual(self.client.get(reverse("core:dashboard")).context["todo"], [])
        self.assertContains(self.client.get(reverse("core:dashboard")), "Nothing is late or waiting for you.")

    def test_an_empty_filtered_list_offers_to_clear_the_filters(self):
        self.person("Super Admin")
        self.assertNotContains(self.client.get(reverse("sales:customer_list")), "Clear the filters")
        self.assertContains(self.client.get(reverse("sales:customer_list") + "?q=zzz"), "Clear the filters")

    def test_colours_are_easy_to_read(self):
        """4.5 to 1 is what the WCAG guideline asks for normal text."""
        source = (project_settings.BASE_DIR / "tailwind.config.js").read_text(encoding="utf8")
        flat = dict(re.findall(r'(\w+): "(#[0-9a-f]{6})"', source))
        pairs = re.findall(r'(\w+): \{ DEFAULT: "(#[0-9a-f]{6})", soft: "(#[0-9a-f]{6})" \}', source)
        self.assertEqual(len(pairs), 3)
        brand = re.search(r"--brand: (#[0-9a-f]{6})", (project_settings.BASE_DIR / "static_src/input.css").read_text(encoding="utf8"))[1]
        checks = [(flat["ink"], flat["page"]), (flat["muted"], flat["page"]), (brand, flat["page"])] + [(dark, soft) for _name, dark, soft in pairs]
        for text, behind in checks:
            with self.subTest(text=text, behind=behind):
                self.assertGreaterEqual(contrast_with_white(text) / contrast_with_white(behind), 4.5)

    def test_templates_use_the_named_colours(self):
        """So one change in tailwind.config.js changes every page."""
        for path in (project_settings.BASE_DIR / "templates").rglob("*.html"):
            self.assertNotRegex(path.read_text(encoding="utf8"), r"(gray|slate|blue|red|amber|green)-\d{2,3}\b", path.name)
