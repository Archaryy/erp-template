from django.contrib.auth.models import Group, Permission, User
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from datetime import date, timedelta

from apps.core.models import AuditLog, CompanyProfile

from .models import Department, Employee, LeaveRequest, LeaveType, Position

class HrdTestCase(TestCase):
    def login_with(self, *codenames):
        user = User.objects.create_user("u", password="x")
        for codename in codenames:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label="hrd", codename=codename)
            )
        self.client.login(username="u", password="x")


class DepartmentTests(HrdTestCase):
    def test_no_key_gets_403(self):
        self.login_with()
        response = self.client.get(reverse("hrd:department_list"))
        self.assertEqual(response.status_code, 403)

    def test_viewer_can_list_but_not_create(self):
        self.login_with("view_department")
        self.assertEqual(self.client.get(reverse("hrd:department_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("hrd:department_create")).status_code, 403)

    def test_editor_can_create_and_it_is_audited(self):
        self.login_with("view_department", "add_department")
        response = self.client.post(reverse("hrd:department_create"), {
            "name": "Finance",
            "description": "",
            "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Department.objects.filter(name="Finance").exists())
        self.assertTrue(
            AuditLog.objects.filter(model_name="Department", action="created").exists()
        )


class PositionTests(HrdTestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Sales")

    def test_no_key_gets_403(self):
        self.login_with()
        response = self.client.get(reverse("hrd:position_list"))
        self.assertEqual(response.status_code, 403)

    def test_editor_can_create_and_it_is_audited(self):
        self.login_with("view_position", "add_position")
        response = self.client.post(reverse("hrd:position_create"), {
            "title": "Sales Rep",
            "department": self.dept.pk,
            "description": "",
            "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Position.objects.filter(title="Sales Rep").exists())
        self.assertTrue(
            AuditLog.objects.filter(model_name="Position", action="created").exists()
        )

    def test_same_title_twice_in_one_department_is_rejected(self):
        Position.objects.create(title="Manager", department=self.dept)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Position.objects.create(title="Manager", department=self.dept)

    def test_department_with_positions_cannot_be_deleted(self):
        Position.objects.create(title="Manager", department=self.dept)
        with self.assertRaises(ProtectedError):
            self.dept.delete()

class EmployeeTests(HrdTestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Sales")
        self.other_dept = Department.objects.create(name="Finance")
        self.position = Position.objects.create(title="Sales Rep", department=self.dept)

    def make_employee(self, number, first, email):
        return Employee.objects.create(
            employee_number=number, first_name=first, last_name="Lee", email=email,
            department=self.dept, position=self.position, hire_date=date(2024, 1, 1),
        )

    def post_data(self, **overrides):
        data = {
            "employee_number": "E100", "first_name": "Ann", "last_name": "Lee",
            "email": "ann@example.com", "phone": "", "department": self.dept.pk,
            "position": self.position.pk, "manager": "", "user": "",
            "hire_date": "2024-01-15", "status": "probation",
        }
        data.update(overrides)
        return data

    def test_no_key_gets_403(self):
        self.login_with()
        response = self.client.get(reverse("hrd:employee_list"))
        self.assertEqual(response.status_code, 403)

    def test_editor_can_create_and_it_is_audited(self):
        self.login_with("view_employee", "add_employee")
        response = self.client.post(reverse("hrd:employee_create"), self.post_data())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Employee.objects.filter(employee_number="E100").exists())
        self.assertTrue(
            AuditLog.objects.filter(model_name="Employee", action="created").exists()
        )

    def test_position_from_another_department_is_rejected(self):
        self.login_with("view_employee", "add_employee")
        response = self.client.post(
            reverse("hrd:employee_create"), self.post_data(department=self.other_dept.pk)
        )
        self.assertEqual(response.status_code, 200)  # form shown again with an error
        self.assertFalse(Employee.objects.exists())

    def test_search_filters_the_list(self):
        self.make_employee("E1", "Ann", "ann@example.com")
        self.make_employee("E2", "Bob", "bob@example.com")
        self.login_with("view_employee")
        response = self.client.get(reverse("hrd:employee_list"), {"q": "ann"})
        self.assertContains(response, "Ann")
        self.assertNotContains(response, "Bob")
    def test_hr_can_create_employee_with_login(self):
        Group.objects.create(name="Employee")
        self.login_with("view_employee", "add_employee", "create_employee_login")
        response = self.client.post(
            reverse("hrd:employee_create"), self.post_data(create_login="on", role="")
        )
        self.assertEqual(response.status_code, 302)
        employee = Employee.objects.get(employee_number="E100")
        self.assertIsNotNone(employee.user)
        self.assertEqual(employee.user.username, "ann")
        self.assertTrue(employee.user.groups.filter(name="Employee").exists())
        self.assertTrue(employee.user.has_usable_password())

    def test_without_the_key_no_login_is_created(self):
        self.login_with("view_employee", "add_employee")
        users_before = User.objects.count()
        self.client.post(
            reverse("hrd:employee_create"), self.post_data(create_login="on", role="")
        )
        self.assertEqual(User.objects.count(), users_before)
        self.assertIsNone(Employee.objects.get(employee_number="E100").user)

    def test_cannot_give_an_admin_role(self):
        boss_group = Group.objects.create(name="Boss")
        boss_group.permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="manage_users")
        )
        self.login_with("view_employee", "add_employee", "create_employee_login")
        response = self.client.post(
            reverse("hrd:employee_create"),
            self.post_data(create_login="on", role=boss_group.pk),
        )
        self.assertEqual(response.status_code, 200)  # rejected, form shown again
        self.assertFalse(Employee.objects.exists())

    def test_cannot_link_existing_user_and_create_login(self):
        existing = User.objects.create_user("someone", password="x")
        self.login_with("view_employee", "add_employee", "create_employee_login")
        response = self.client.post(
            reverse("hrd:employee_create"),
            self.post_data(create_login="on", role="", user=existing.pk),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Employee.objects.exists())

    def test_position_options_lists_only_that_departments_active_positions(self):
        Position.objects.create(title="Accountant", department=self.other_dept)
        Position.objects.create(title="Old Role", department=self.dept, is_active=False)
        self.login_with("view_employee", "add_employee")
        response = self.client.get(reverse("hrd:position_options"), {"department": self.dept.pk})
        self.assertContains(response, "Sales Rep")
        self.assertNotContains(response, "Accountant")
        self.assertNotContains(response, "Old Role")

    def test_position_options_needs_permission(self):
        self.login_with("view_employee")  # can look, but not add or change
        response = self.client.get(reverse("hrd:position_options"), {"department": self.dept.pk})
        self.assertEqual(response.status_code, 403)

    def test_form_offers_only_unlinked_users(self):
        linked = User.objects.create_user("linkeduser", password="x")
        User.objects.create_user("freeuser", password="x")
        zed = self.make_employee("E9", "Zed", "zed@example.com")
        zed.user = linked
        zed.save()
        self.login_with("view_employee", "add_employee")
        response = self.client.get(reverse("hrd:employee_create"))
        self.assertContains(response, "freeuser")
        self.assertNotContains(response, "linkeduser")

    def test_form_hides_inactive_departments(self):
        Department.objects.create(name="Closed Dept", is_active=False)
        self.login_with("view_employee", "add_employee")
        response = self.client.get(reverse("hrd:employee_create"))
        self.assertNotContains(response, "Closed Dept")

    def test_create_form_can_be_prefilled_from_a_user(self):
        user = User.objects.create_user(
            "pre", password="x", email="pre@example.com", first_name="Pre", last_name="Fill"
        )
        self.login_with("view_employee", "add_employee")
        response = self.client.get(reverse("hrd:employee_create"), {"user": user.pk})
        self.assertContains(response, "pre@example.com")


class LeaveTests(HrdTestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Sales")
        self.pos = Position.objects.create(title="Rep", department=self.dept)
        self.leave_type = LeaveType.objects.create(name="Annual", days_per_year=12)
        self.mgr_user = User.objects.create_user("mgr", password="x")
        self.ann_user = User.objects.create_user("ann", password="x")
        self.mgr = self.make_employee("E1", "Mia", "mia@example.com", self.mgr_user)
        self.ann = self.make_employee("E2", "Ann", "ann@example.com", self.ann_user, manager=self.mgr)

    def make_employee(self, number, first, email, user=None, manager=None):
        return Employee.objects.create(
            employee_number=number, first_name=first, last_name="Lee", email=email,
            department=self.dept, position=self.pos, hire_date=date(2024, 1, 1),
            user=user, manager=manager,
        )

    def make_request(self):
        return LeaveRequest.objects.create(
            employee=self.ann, leave_type=self.leave_type,
            start_date=date(2026, 3, 3), end_date=date(2026, 3, 5),
        )

    def request_data(self, start, end):
        return {"leave_type": self.leave_type.pk, "start_date": start, "end_date": end, "reason": ""}

    def test_employee_can_request_leave(self):
        self.client.login(username="ann", password="x")
        response = self.client.post(
            reverse("hrd:leave_create"), self.request_data("2026-03-03", "2026-03-05")
        )
        self.assertEqual(response.status_code, 302)
        leave = LeaveRequest.objects.get()
        self.assertEqual(leave.employee, self.ann)
        self.assertEqual(leave.status, "pending")
        self.assertEqual(leave.days, 3)

    def test_end_before_start_is_rejected(self):
        self.client.login(username="ann", password="x")
        response = self.client.post(
            reverse("hrd:leave_create"), self.request_data("2026-03-05", "2026-03-03")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(LeaveRequest.objects.exists())

    def test_overlapping_request_is_rejected(self):
        self.make_request()
        self.client.login(username="ann", password="x")
        response = self.client.post(
            reverse("hrd:leave_create"), self.request_data("2026-03-04", "2026-03-06")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(LeaveRequest.objects.count(), 1)

    def test_manager_can_approve_direct_report(self):
        leave = self.make_request()
        self.client.login(username="mgr", password="x")
        response = self.client.post(
            reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve", "note": "Enjoy"}
        )
        self.assertEqual(response.status_code, 302)
        leave.refresh_from_db()
        self.assertEqual(leave.status, "approved")
        self.assertEqual(leave.reviewed_by, self.mgr_user)

    def test_cannot_approve_own_request_even_with_approver_key(self):
        leave = self.make_request()
        self.ann_user.user_permissions.add(
            Permission.objects.get(content_type__app_label="hrd", codename="approve_leaverequest")
        )
        self.client.login(username="ann", password="x")
        response = self.client.post(
            reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve"}
        )
        self.assertEqual(response.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, "pending")

    def test_stranger_cannot_approve(self):
        leave = self.make_request()
        User.objects.create_user("eve", password="x")
        self.client.login(username="eve", password="x")
        response = self.client.post(
            reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve"}
        )
        self.assertEqual(response.status_code, 403)

    def test_self_approval_allowed_when_company_switch_is_on(self):
        leave = self.make_request()
        self.ann_user.user_permissions.add(
            Permission.objects.get(content_type__app_label="hrd", codename="approve_leaverequest")
        )
        company = CompanyProfile.load()
        company.allow_self_approval = True
        company.save()
        self.client.login(username="ann", password="x")
        response = self.client.post(
            reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve"}
        )
        self.assertEqual(response.status_code, 302)
        leave.refresh_from_db()
        self.assertEqual(leave.status, "approved")

    def test_switch_on_still_needs_the_approver_key(self):
        leave = self.make_request()
        company = CompanyProfile.load()
        company.allow_self_approval = True
        company.save()
        self.client.login(username="ann", password="x")  # no approver key
        response = self.client.post(
            reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve"}
        )
        self.assertEqual(response.status_code, 403)

class ProfileAndDashboardTests(HrdTestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Sales")
        self.pos = Position.objects.create(title="Rep", department=self.dept)

    def test_employee_sees_own_profile(self):
        user = User.objects.create_user("ann", password="x")
        Employee.objects.create(
            employee_number="E1", first_name="Ann", last_name="Lee", email="a@x.com",
            department=self.dept, position=self.pos, hire_date=date(2024, 1, 1), user=user,
        )
        self.client.login(username="ann", password="x")
        response = self.client.get(reverse("hrd:my_profile"))
        self.assertContains(response, "Ann Lee")

    def test_user_without_employee_record_is_redirected(self):
        User.objects.create_user("nobody", password="x")
        self.client.login(username="nobody", password="x")
        response = self.client.get(reverse("hrd:my_profile"))
        self.assertEqual(response.status_code, 302)

    def test_dashboard_shows_hrd_counters(self):
        Employee.objects.create(
            employee_number="E1", first_name="Ann", last_name="Lee", email="a@x.com",
            department=self.dept, position=self.pos, hire_date=date(2024, 1, 1),
        )
        self.login_with("view_employee")
        user = User.objects.get(username="u")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_hrd")
        )
        response = self.client.get(reverse("core:dashboard"))
        self.assertContains(response, "1 active employees")

    def test_dashboard_names_who_is_out_today(self):
        kind = LeaveType.objects.create(name="Annual", days_per_year=12)
        for number, first, start, end, status in (
            ("E1", "Ann", date.today(), date.today(), "approved"),                         # out today
            ("E2", "Bob", date.today(), date.today(), "pending"),                          # not approved
            ("E3", "Cy", date.today() - timedelta(days=5), date.today() - timedelta(days=3), "approved"),  # past
        ):
            employee = Employee.objects.create(
                employee_number=number, first_name=first, last_name="Lee", email=f"{first}@x.com",
                department=self.dept, position=self.pos, hire_date=date(2024, 1, 1),
            )
            LeaveRequest.objects.create(employee=employee, leave_type=kind,
                                        start_date=start, end_date=end, status=status)
        self.login_with("view_employee")
        User.objects.get(username="u").user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_hrd"))
        response = self.client.get(reverse("core:dashboard"))
        self.assertContains(response, "Out today: Ann Lee")
        self.assertNotContains(response, "Bob Lee")
        self.assertNotContains(response, "Cy Lee")

class LeaveListSearchTests(HrdTestCase):
    """The HR 'all leave requests' list can be searched by employee."""

    def setUp(self):
        dept = Department.objects.create(name="Sales")
        pos = Position.objects.create(title="Rep", department=dept)
        kind = LeaveType.objects.create(name="Annual", days_per_year=12)
        for number, first in (("E1", "Mia"), ("E2", "Ann")):
            employee = Employee.objects.create(
                employee_number=number, first_name=first, last_name="Lee", email=f"{first}@example.com",
                department=dept, position=pos, hire_date=date(2024, 1, 1),
            )
            LeaveRequest.objects.create(
                employee=employee, leave_type=kind,
                start_date=date(2026, 3, 3), end_date=date(2026, 3, 5),
            )
        self.login_with("view_leaverequest")
        self.url = reverse("hrd:leave_all")

    def test_without_a_search_everyone_is_listed(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Mia Lee")
        self.assertContains(response, "Ann Lee")

    def test_search_by_name(self):
        response = self.client.get(self.url + "?q=mia")
        self.assertContains(response, "Mia Lee")
        self.assertNotContains(response, "Ann Lee")

    def test_search_by_employee_number(self):
        response = self.client.get(self.url + "?q=E2")
        self.assertContains(response, "Ann Lee")
        self.assertNotContains(response, "Mia Lee")

    def test_search_and_status_work_together(self):
        LeaveRequest.objects.filter(employee__first_name="Mia").update(status="approved")
        response = self.client.get(self.url + "?q=lee&status=approved")
        self.assertContains(response, "Mia Lee")
        self.assertNotContains(response, "Ann Lee")


class ManagerDropdownTests(HrdTestCase):
    """The Manager dropdown offers only working people in manager-level positions."""

    def setUp(self):
        self.dept = Department.objects.create(name="Sales")
        self.lead_pos = Position.objects.create(title="Sales Manager", department=self.dept, is_managerial=True)
        self.staff_pos = Position.objects.create(title="Sales Rep", department=self.dept)
        self.boss = self.make("E1", "Boss", self.lead_pos)
        self.worker = self.make("E2", "Worker", self.staff_pos)
        self.gone = self.make("E3", "Gone", self.lead_pos, status="resigned")
        self.login_with("view_employee", "add_employee", "change_employee", "view_position", "add_position", "change_position")

    def make(self, number, first, position, status="active", manager=None):
        return Employee.objects.create(
            employee_number=number, first_name=first, last_name="Lee", email=f"{first}@example.com".lower(),
            department=self.dept, position=position, hire_date=date(2024, 1, 1),
            status=status, manager=manager,
        )

    def choices(self, response):
        return set(response.context["form"].fields["manager"].queryset)

    def test_only_working_people_in_manager_level_positions_are_offered(self):
        response = self.client.get(reverse("hrd:employee_create"))
        self.assertEqual(self.choices(response), {self.boss})

    def test_nobody_is_offered_as_their_own_manager(self):
        other_boss = self.make("E4", "Other", self.lead_pos)
        response = self.client.get(reverse("hrd:employee_edit", args=[self.boss.pk]))
        self.assertEqual(self.choices(response), {other_boss})

    def test_an_existing_manager_stays_listed_even_if_their_position_is_no_longer_manager_level(self):
        report = self.make("E5", "Report", self.staff_pos, manager=self.boss)
        Position.objects.filter(pk=self.lead_pos.pk).update(is_managerial=False)
        response = self.client.get(reverse("hrd:employee_edit", args=[report.pk]))
        self.assertIn(self.boss, self.choices(response))

    def test_a_crafted_post_cannot_pick_someone_who_is_not_a_manager(self):
        data = {
            "employee_number": "E9", "first_name": "New", "last_name": "Hire", "email": "new@example.com",
            "phone": "", "department": self.dept.pk, "position": self.staff_pos.pk,
            "manager": self.worker.pk,  # not manager level: the form must refuse
            "hire_date": "2026-01-05", "status": "active", "user": "",
        }
        response = self.client.post(reverse("hrd:employee_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Employee.objects.filter(employee_number="E9").exists())
        data["manager"] = self.boss.pk
        self.assertEqual(self.client.post(reverse("hrd:employee_create"), data).status_code, 302)
        self.assertEqual(Employee.objects.get(employee_number="E9").manager, self.boss)

    def test_position_form_saves_the_manager_level_flag(self):
        response = self.client.post(reverse("hrd:position_create"), {
            "title": "Team Lead", "department": self.dept.pk, "description": "",
            "is_managerial": "on", "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Position.objects.get(title="Team Lead").is_managerial)

    def test_position_list_marks_manager_level_positions(self):
        response = self.client.get(reverse("hrd:position_list"))
        self.assertContains(response, "manager level", count=1)
