from decimal import Decimal
from unittest import mock
from django.core.exceptions import ValidationError
from django.contrib.auth.models import Group, Permission, User
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from datetime import date, datetime, timedelta, timezone as dt_timezone

from apps.core.models import AuditLog, CompanyProfile

from .models import Attendance, Candidate, Department, Employee, JobOpening, LeaveRequest, LeaveType, Payslip, Position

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


from io import StringIO  # noqa: E402

from django.core.management import call_command  # noqa: E402

from django.test import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from .services import (  # noqa: E402
    AttendanceRefused, CandidateRefused, check_in, check_out, move_candidate,
)


class AttendanceTestCase(TestCase):
    def setUp(self):
        dept = Department.objects.create(name="Ops")
        pos = Position.objects.create(title="Staff", department=dept)
        self.dept, self.pos = dept, pos
        self.ann = self.person("ann", "E1")
        self.bob = self.person("bob", "E2")

    def person(self, username, number, status="active"):
        user = User.objects.create_user(username, password="x")
        return Employee.objects.create(
            employee_number=number, first_name=username.title(), last_name="Lee",
            email=f"{username}@example.com", department=self.dept, position=self.pos,
            hire_date=date(2024, 1, 1), user=user, status=status,
        )

    @staticmethod
    def at(hour, minute=0, day=18):
        return datetime(2026, 12, day, hour, minute, tzinfo=dt_timezone.utc)


class AttendanceServiceTests(AttendanceTestCase):
    def test_check_in_then_out_records_the_day_and_hours(self):
        check_in(self.ann, now=self.at(8, 30))
        record = check_out(self.ann, now=self.at(17, 0))
        self.assertEqual((record.work_date, record.hours), (date(2026, 12, 18), 8.5))

    def test_hours_is_empty_until_checked_out(self):
        self.assertIsNone(check_in(self.ann, now=self.at(8)).hours)

    def test_cannot_check_in_twice_on_the_same_day(self):
        check_in(self.ann, now=self.at(8))
        with self.assertRaises(AttendanceRefused):
            check_in(self.ann, now=self.at(9))
        self.assertEqual(Attendance.objects.count(), 1)

    def test_next_day_is_a_new_record(self):
        check_in(self.ann, now=self.at(8, day=18))
        check_in(self.ann, now=self.at(8, day=19))
        self.assertEqual(Attendance.objects.count(), 2)

    def test_check_out_needs_a_check_in_and_only_works_once(self):
        with self.assertRaises(AttendanceRefused):
            check_out(self.ann, now=self.at(17))
        check_in(self.ann, now=self.at(8))
        check_out(self.ann, now=self.at(17))
        with self.assertRaises(AttendanceRefused):
            check_out(self.ann, now=self.at(18))
        self.assertEqual(Attendance.objects.get().check_out, self.at(17))

    def test_forgetting_to_check_out_does_not_leak_into_the_next_day(self):
        check_in(self.ann, now=self.at(8, day=17))          # never checked out
        with self.assertRaises(AttendanceRefused):
            check_out(self.ann, now=self.at(17, day=18))    # a new day: check in first
        self.assertIsNone(Attendance.objects.get().check_out)
        check_in(self.ann, now=self.at(8, day=18))
        self.assertEqual(Attendance.objects.count(), 2)

    def test_one_persons_check_in_does_not_count_for_another(self):
        check_in(self.ann, now=self.at(8))
        with self.assertRaises(AttendanceRefused):
            check_out(self.bob, now=self.at(10))   # bob never checked in
        self.assertIsNone(Attendance.objects.get(employee=self.ann).check_out)

    def test_people_who_left_cannot_check_in(self):
        for status in ("resigned", "terminated"):
            gone = self.person(f"gone{status}", f"G-{status}", status=status)
            with self.assertRaises(AttendanceRefused):
                check_in(gone, now=self.at(8))
        self.assertEqual(Attendance.objects.count(), 0)

    def test_database_refuses_a_second_row_for_the_same_day(self):
        Attendance.objects.create(employee=self.ann, work_date=date(2026, 12, 18), check_in=self.at(8))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Attendance.objects.create(employee=self.ann, work_date=date(2026, 12, 18), check_in=self.at(9))

    @override_settings(TIME_ZONE="Asia/Jakarta")
    def test_the_day_follows_the_company_timezone(self):
        # 20:00 UTC on the 18th is already 03:00 on the 19th in Jakarta.
        record = check_in(self.ann, now=self.at(20))
        self.assertEqual(record.work_date, date(2026, 12, 19))

    def test_changes_are_audited(self):
        check_in(self.ann, now=self.at(8))
        self.assertTrue(AuditLog.objects.filter(model_name="Attendance", action="created").exists())


class MyAttendancePageTests(AttendanceTestCase):
    def go(self, name, method="get"):
        return getattr(self.client, method)(reverse(f"hrd:{name}"))

    def test_buttons_follow_the_state_of_the_day(self):
        self.client.login(username="ann", password="x")
        self.assertContains(self.go("my_attendance"), "Check in</button>")
        self.assertRedirects(self.go("attendance_check_in", "post"), reverse("hrd:my_attendance"))
        page = self.go("my_attendance")
        self.assertContains(page, "Check out</button>")
        self.assertNotContains(page, "Check in</button>")
        self.go("attendance_check_out", "post")
        page = self.go("my_attendance")
        self.assertContains(page, "Done for today")
        self.assertNotContains(page, "</button>Check")

    def test_double_click_shows_a_message_not_an_error(self):
        self.client.login(username="ann", password="x")
        self.go("attendance_check_in", "post")
        response = self.client.post(reverse("hrd:attendance_check_in"), follow=True)
        self.assertContains(response, "already checked in")
        self.assertEqual(Attendance.objects.count(), 1)

    def test_you_only_ever_see_your_own_records(self):
        check_in(self.bob, now=timezone.now())
        Attendance.objects.filter(employee=self.bob).update(note="bobs private note")
        self.client.login(username="ann", password="x")
        self.assertNotContains(self.go("my_attendance"), "bobs private note")

    def test_actions_need_login_and_post(self):
        self.assertEqual(self.go("attendance_check_in", "post").status_code, 302)
        self.assertEqual(Attendance.objects.count(), 0)
        self.client.login(username="ann", password="x")
        self.assertEqual(self.go("attendance_check_in").status_code, 405)

    def test_login_without_an_employee_record_gets_a_friendly_notice(self):
        User.objects.create_user("nobody", password="x")
        self.client.login(username="nobody", password="x")
        self.assertContains(self.go("my_attendance"), "not linked")
        response = self.client.post(reverse("hrd:attendance_check_in"), follow=True)
        self.assertContains(response, "not linked")
        self.assertEqual(Attendance.objects.count(), 0)

    def test_month_summary_adds_up_hours(self):
        today = timezone.localdate()
        for offset, hours in ((0, 8), (1, 4)):
            day = today.replace(day=1) + timedelta(days=offset)
            start = datetime(day.year, day.month, day.day, 8, tzinfo=dt_timezone.utc)
            Attendance.objects.create(employee=self.ann, work_date=day, check_in=start,
                                      check_out=start + timedelta(hours=hours))
        self.client.login(username="ann", password="x")
        self.assertContains(self.go("my_attendance"), "2 days, 12 hours")


class AttendanceReportTests(AttendanceTestCase):
    """The HR side: who is in today, and the monthly totals."""

    FRIDAY, SATURDAY = date(2026, 12, 18), date(2026, 12, 19)

    def setUp(self):
        super().setUp()
        hr = User.objects.create_user("hr", password="x")
        hr.user_permissions.add(
            Permission.objects.get(content_type__app_label="hrd", codename="view_all_attendance"))
        self.client.login(username="hr", password="x")

    def day(self, **params):
        return self.client.get(reverse("hrd:attendance_day"), params)

    def states(self, response):
        return {r["employee"].first_name: r["state"] for r in response.context["rows"]}

    def test_each_person_is_present_on_leave_or_missing(self):
        check_in(self.ann, now=self.at(8))
        kind = LeaveType.objects.create(name="Annual", days_per_year=12)
        cy = self.person("cy", "E3")
        LeaveRequest.objects.create(employee=cy, leave_type=kind, status="approved",
                                    start_date=self.FRIDAY, end_date=self.FRIDAY)
        LeaveRequest.objects.create(employee=self.bob, leave_type=kind, status="pending",
                                    start_date=self.FRIDAY, end_date=self.FRIDAY)
        response = self.day(date="2026-12-18")
        self.assertEqual(self.states(response), {"Ann": "present", "Bob": "none", "Cy": "leave"})
        self.assertEqual(response.context["summary"], {"present": 1, "leave": 1, "none": 1, "total": 3})

    def test_an_open_record_is_still_in_today_but_missing_on_a_past_day(self):
        long_ago = timezone.now() - timedelta(days=3)
        check_in(self.ann, now=long_ago)
        self.assertContains(self.day(date=timezone.localdate(long_ago).isoformat()), ">missing<")
        now = timezone.now()
        check_in(self.bob, now=now)
        page = self.day(date=timezone.localdate(now).isoformat())
        self.assertContains(page, "still in")

    def test_weekends_are_not_called_missing(self):
        self.assertEqual(set(self.states(self.day(date="2026-12-19")).values()), {"weekend"})

    def test_someone_who_worked_that_day_stays_on_that_days_list_after_leaving(self):
        check_in(self.bob, now=self.at(8))
        Employee.objects.filter(pk=self.bob.pk).update(status="resigned")
        self.assertIn("Bob", self.states(self.day(date="2026-12-18")))
        self.assertNotIn("Bob", self.states(self.day(date="2026-12-17")))

    def test_people_not_yet_hired_are_left_off(self):
        Employee.objects.filter(pk=self.bob.pk).update(hire_date=date(2027, 1, 4))
        self.assertNotIn("Bob", self.states(self.day(date="2026-12-18")))

    def test_search_and_department_filters(self):
        other = Department.objects.create(name="Sales")
        Employee.objects.filter(pk=self.bob.pk).update(department=other)
        self.assertEqual(set(self.states(self.day(date="2026-12-18", q="ann"))), {"Ann"})
        self.assertEqual(set(self.states(self.day(date="2026-12-18", department=other.pk))), {"Bob"})

    def test_a_bad_date_falls_back_to_today(self):
        for bad in ("nonsense", "2026-13-45", ""):
            response = self.day(date=bad)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["day"], timezone.localdate())

    def test_a_long_list_is_paged(self):
        for n in range(30):
            self.person(f"user{n}", f"P{n}")
        response = self.day(date="2026-12-18")
        self.assertEqual(len(response.context["rows"]), 25)
        self.assertEqual(response.context["summary"]["total"], 32)  # counts cover every page

    def test_monthly_totals(self):
        check_in(self.ann, now=self.at(8, day=1)); check_out(self.ann, now=self.at(16, day=1))
        check_in(self.ann, now=self.at(8, day=2)); check_out(self.ann, now=self.at(12, day=2))
        check_in(self.ann, now=self.at(8, day=3))                      # forgot to check out
        check_in(self.bob, now=self.at(9, day=1)); check_out(self.bob, now=self.at(10, day=1))
        Attendance.objects.create(employee=self.ann, work_date=date(2026, 11, 30),
                                  check_in=datetime(2026, 11, 30, 8, tzinfo=dt_timezone.utc),
                                  check_out=datetime(2026, 11, 30, 18, tzinfo=dt_timezone.utc))
        Attendance.objects.create(employee=self.ann, work_date=date(2027, 1, 4),   # the next month
                                  check_in=datetime(2027, 1, 4, 8, tzinfo=dt_timezone.utc),
                                  check_out=datetime(2027, 1, 4, 18, tzinfo=dt_timezone.utc))
        response = self.client.get(reverse("hrd:attendance_month"), {"month": "2026-12"})
        rows = {r["employee"].first_name: r for r in response.context["rows"]}
        self.assertEqual((rows["Ann"]["days"], rows["Ann"]["hours"], rows["Ann"]["open"]), (3, 12.0, 1))
        self.assertEqual((rows["Bob"]["days"], rows["Bob"]["hours"], rows["Bob"]["open"]), (1, 1.0, 0))

    def test_people_with_no_records_show_zeros_and_bad_months_fall_back(self):
        response = self.client.get(reverse("hrd:attendance_month"), {"month": "2026-12"})
        self.assertEqual({r["days"] for r in response.context["rows"]}, {0})
        for bad in ("x", "2026-99", "2026"):
            self.assertEqual(self.client.get(reverse("hrd:attendance_month"), {"month": bad}).status_code, 200)

    def test_one_persons_month_page_lists_only_their_days_in_that_month(self):
        check_in(self.ann, now=self.at(8, day=1))
        check_in(self.bob, now=self.at(8, day=1))
        Attendance.objects.create(employee=self.ann, work_date=date(2026, 11, 30),
                                  check_in=datetime(2026, 11, 30, 8, tzinfo=dt_timezone.utc))
        response = self.client.get(reverse("hrd:attendance_employee", args=[self.ann.pk]), {"month": "2026-12"})
        self.assertEqual([r.employee for r in response.context["records"]], [self.ann])
        self.assertEqual(response.context["open"], 1)
        self.assertEqual(self.client.get(reverse("hrd:attendance_employee", args=[9999])).status_code, 404)

    def test_the_hr_pages_need_the_key(self):
        self.client.login(username="ann", password="x")   # an ordinary employee
        for name, args in (("attendance_day", []), ("attendance_month", []), ("attendance_employee", [self.bob.pk])):
            self.assertEqual(self.client.get(reverse(f"hrd:{name}", args=args)).status_code, 403, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("hrd:attendance_day")).status_code, 302)

    def test_which_roles_hold_the_key(self):
        from django.core.management import call_command
        call_command("seed_roles", stdout=StringIO())
        def has(role):
            return Group.objects.get(name=role).permissions.filter(codename="view_all_attendance").exists()
        self.assertTrue(all(has(r) for r in ("HR Manager", "HR Staff", "Super Admin", "Company Admin", "Finance")))
        self.assertFalse(any(has(r) for r in ("Sales Rep", "Sales Manager", "Marketing Staff", "Employee")))


class AttendanceCorrectionTests(AttendanceTestCase):
    """HR fixes a forgotten check-out or adds a forgotten day, always with a reason."""

    DAY = date(2026, 12, 14)   # a Monday

    def setUp(self):
        super().setUp()
        self.hr = User.objects.create_user("hr", password="x")
        for key in ("view_all_attendance", "add_attendance", "change_attendance"):
            self.hr.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename=key))
        self.client.login(username="hr", password="x")
        self.record = Attendance.objects.create(
            employee=self.ann, work_date=self.DAY, check_in=self.at(8, day=14), note="")

    def edit(self, **data):
        body = {"check_in": "08:30", "check_out": "17:00", "note": "Forgot to check out"}
        body.update(data)
        return self.client.post(reverse("hrd:attendance_edit", args=[self.record.pk]), body)

    def add(self, **data):
        body = {"work_date": "2026-12-15", "check_in": "09:00", "check_out": "18:00", "note": "Was on site"}
        body.update(data)
        return self.client.post(reverse("hrd:attendance_add", args=[self.bob.pk]), body)

    def test_fixing_a_missing_check_out(self):
        response = self.edit()
        self.assertRedirects(response, reverse("hrd:attendance_employee", args=[self.ann.pk]) + "?month=2026-12")
        self.record.refresh_from_db()
        self.assertEqual((self.record.hours, self.record.note), (8.5, "Forgot to check out"))
        self.assertEqual(self.record.work_date, self.DAY)

    def test_a_reason_is_required(self):
        self.assertContains(self.edit(note=""), "This field is required")
        self.record.refresh_from_db()
        self.assertIsNone(self.record.check_out)

    def test_check_out_must_be_after_check_in(self):
        self.assertContains(self.edit(check_in="17:00", check_out="08:00"), "must be after")
        self.assertContains(self.edit(check_in="09:00", check_out="09:00"), "must be after")
        self.record.refresh_from_db()
        self.assertIsNone(self.record.check_out)

    def test_adding_a_day_someone_forgot(self):
        self.add()
        added = Attendance.objects.get(employee=self.bob)
        self.assertEqual((added.work_date, added.hours, added.note), (date(2026, 12, 15), 9.0, "Was on site"))

    def test_cannot_add_a_second_record_for_the_same_day_or_a_future_day(self):
        self.add()
        self.assertContains(self.add(), "already a record")
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertContains(self.add(work_date=tomorrow), "in the future")
        self.assertEqual(Attendance.objects.filter(employee=self.bob).count(), 1)

    def test_times_are_read_in_the_company_timezone(self):
        from apps.core.models import CompanyProfile
        company = CompanyProfile.load()
        company.timezone = "Asia/Jakarta"
        company.save()
        self.edit(check_in="08:00", check_out="16:00")
        self.record.refresh_from_db()
        self.assertEqual(self.record.check_in, datetime(2026, 12, 14, 1, 0, tzinfo=dt_timezone.utc))

    def test_corrections_are_in_the_audit_log(self):
        self.edit()
        self.assertTrue(AuditLog.objects.filter(model_name="Attendance", action="updated").exists())

    def test_it_needs_the_keys(self):
        self.client.login(username="ann", password="x")
        self.assertEqual(self.edit().status_code, 403)
        self.assertEqual(self.add().status_code, 403)
        viewer = User.objects.create_user("viewer", password="x")
        viewer.user_permissions.add(Permission.objects.get(codename="view_all_attendance"))
        self.client.login(username="viewer", password="x")
        page = self.client.get(reverse("hrd:attendance_employee", args=[self.ann.pk]), {"month": "2026-12"})
        self.assertNotContains(page, "Correct</a>")
        self.assertNotContains(page, "Add a day")
        self.assertEqual(self.edit().status_code, 403)
        self.record.refresh_from_db()
        self.assertIsNone(self.record.check_out)

    def test_links_appear_for_those_who_may_use_them(self):
        page = self.client.get(reverse("hrd:attendance_employee", args=[self.ann.pk]), {"month": "2026-12"})
        self.assertContains(page, "Correct</a>")
        self.assertContains(page, "Add a day")
        day = self.client.get(reverse("hrd:attendance_day"), {"date": "2026-12-15"})
        self.assertContains(day, "/attendance/employee/")
        self.assertContains(day, ">Add</a>")

    def test_dashboard_counts_who_checked_in_today(self):
        check_in(self.ann, now=timezone.now())
        check_in(self.bob, now=timezone.now())
        hr_user = User.objects.create_user("boss", password="x")
        for key in ("view_employee", "view_all_attendance"):
            hr_user.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename=key))
        hr_user.user_permissions.add(Permission.objects.get(codename="access_hrd"))
        self.client.login(username="boss", password="x")
        self.assertContains(self.client.get(reverse("core:dashboard")), "2 checked in today")


class PayslipModelTests(TestCase):
    def setUp(self):
        dept = Department.objects.create(name="Ops")
        pos = Position.objects.create(title="Clerk", department=dept)
        self.emp = Employee.objects.create(
            employee_number="E1", first_name="Ann", last_name="Lee", email="ann@example.com",
            department=dept, position=pos, hire_date=date(2025, 1, 1),
        )

    def test_net_is_base_plus_allowances_minus_deductions(self):
        slip = Payslip.objects.create(
            employee=self.emp, month=date(2026, 12, 1),
            base_salary=Decimal("5000.00"), allowances=Decimal("300.50"), deductions=Decimal("120.25"),
        )
        self.assertEqual(slip.net, Decimal("5180.25"))

    def test_allowances_and_deductions_default_to_zero(self):
        slip = Payslip.objects.create(employee=self.emp, month=date(2026, 12, 1), base_salary=Decimal("100"))
        self.assertEqual(slip.net, Decimal("100"))
        self.assertEqual(slip.status, Payslip.Status.DRAFT)

    def test_one_payslip_per_employee_per_month(self):
        Payslip.objects.create(employee=self.emp, month=date(2026, 12, 1), base_salary=Decimal("100"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payslip.objects.create(employee=self.emp, month=date(2026, 12, 1), base_salary=Decimal("200"))

    def test_negative_amounts_refused(self):
        slip = Payslip(employee=self.emp, month=date(2026, 12, 1), base_salary=Decimal("-1"))
        with self.assertRaises(ValidationError):
            slip.full_clean()


class PayslipScreenTests(AttendanceTestCase):
    """HR creates and publishes payslips; everybody else sees only their own published ones."""

    def setUp(self):
        super().setUp()
        self.dec = date(2026, 12, 1)

    def login_as(self, employee_or_user, *codenames):
        user = getattr(employee_or_user, "user", employee_or_user)
        for codename in codenames:
            user.user_permissions.add(Permission.objects.get(content_type__app_label="hrd", codename=codename))
        self.client.login(username=user.username, password="x")

    def hr(self):
        hr = User.objects.create_user("hr", password="x")
        self.login_as(hr, "view_all_payslips", "add_payslip", "change_payslip", "delete_payslip")

    def slip(self, employee=None, status="draft", month=None):
        return Payslip.objects.create(
            employee=employee or self.ann, month=month or self.dec, base_salary=Decimal("1000"),
            allowances=Decimal("50"), deductions=Decimal("20"), status=status,
        )

    def form(self, **extra):
        data = {"employee": self.ann.pk, "month": "2026-12", "base_salary": "1000", "allowances": "50", "deductions": "20", "note": ""}
        data.update(extra)
        return data

    # --- HR side
    def test_hr_creates_a_draft_and_month_is_stored_as_the_first(self):
        self.hr()
        response = self.client.post(reverse("hrd:payslip_create"), self.form(month="2026-12"))
        self.assertEqual(response.status_code, 302)
        slip = Payslip.objects.get()
        self.assertEqual(slip.month, self.dec)
        self.assertEqual(slip.status, Payslip.Status.DRAFT)
        self.assertEqual(slip.net, Decimal("1030"))

    def test_second_payslip_for_the_same_month_is_refused_with_a_message(self):
        self.hr()
        self.slip()
        response = self.client.post(reverse("hrd:payslip_create"), self.form())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Payslip.objects.count(), 1)

    def test_people_who_left_are_not_in_the_dropdown(self):
        self.hr()
        gone = self.person("gone", "E9", status="resigned")
        response = self.client.post(reverse("hrd:payslip_create"), self.form(employee=gone.pk))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Payslip.objects.exists())

    def test_list_needs_the_salary_key(self):
        self.login_as(self.ann, "view_employee", "change_employee", "add_attendance")
        self.assertEqual(self.client.get(reverse("hrd:payslip_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("hrd:payslip_create")).status_code, 403)

    def test_list_shows_only_the_chosen_month(self):
        self.hr()
        self.slip()
        self.slip(self.bob, month=date(2026, 11, 1))
        response = self.client.get(reverse("hrd:payslip_list") + "?month=2026-12")
        self.assertContains(response, "Ann Lee")
        self.assertNotContains(response, "Bob Lee")

    def test_edit_a_draft_but_not_who_or_when(self):
        self.hr()
        slip = self.slip()
        self.client.post(reverse("hrd:payslip_edit", args=[slip.pk]), self.form(
            employee=self.bob.pk, month="2026-01", base_salary="2000"))
        slip.refresh_from_db()
        self.assertEqual(slip.base_salary, Decimal("2000"))
        self.assertEqual(slip.employee, self.ann)
        self.assertEqual(slip.month, self.dec)

    def test_published_payslip_cannot_be_edited(self):
        self.hr()
        slip = self.slip(status="published")
        self.client.post(reverse("hrd:payslip_edit", args=[slip.pk]), self.form(base_salary="9999"))
        slip.refresh_from_db()
        self.assertEqual(slip.base_salary, Decimal("1000"))

    def test_publish_then_back_to_draft(self):
        self.hr()
        slip = self.slip()
        self.client.post(reverse("hrd:payslip_publish", args=[slip.pk]))
        slip.refresh_from_db()
        self.assertEqual(slip.status, "published")
        self.client.post(reverse("hrd:payslip_unpublish", args=[slip.pk]))
        slip.refresh_from_db()
        self.assertEqual(slip.status, "draft")

    def test_publish_needs_the_change_key_and_post(self):
        slip = self.slip()
        self.login_as(self.bob, "view_all_payslips", "add_payslip")
        self.assertEqual(self.client.post(reverse("hrd:payslip_publish", args=[slip.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("hrd:payslip_publish", args=[slip.pk])).status_code, 405)
        slip.refresh_from_db()
        self.assertEqual(slip.status, "draft")

    def test_only_drafts_can_be_deleted(self):
        self.hr()
        draft, published = self.slip(), self.slip(self.bob, status="published")
        self.client.post(reverse("hrd:payslip_delete", args=[draft.pk]))
        self.client.post(reverse("hrd:payslip_delete", args=[published.pk]))
        self.assertEqual(list(Payslip.objects.all()), [published])

    def test_delete_needs_the_delete_key(self):
        slip = self.slip()
        self.login_as(self.bob, "view_all_payslips", "change_payslip")
        self.assertEqual(self.client.post(reverse("hrd:payslip_delete", args=[slip.pk])).status_code, 403)
        self.assertTrue(Payslip.objects.exists())

    def test_changes_are_audited(self):
        self.hr()
        slip = self.slip()
        self.client.post(reverse("hrd:payslip_publish", args=[slip.pk]))
        self.assertTrue(AuditLog.objects.filter(model_name="Payslip", action="updated").exists())

    # --- attendance beside the form
    def worked(self, employee, day, hours=8, month=12):
        start = datetime(2026, month, day, 8, tzinfo=dt_timezone.utc)
        Attendance.objects.create(
            employee=employee, work_date=start.date(), check_in=start,
            check_out=start + timedelta(hours=hours) if hours else None,
        )

    def test_attendance_box_counts_only_that_person_and_that_month(self):
        self.worked(self.ann, 1)
        self.worked(self.ann, 31, hours=7.5)
        self.worked(self.ann, 15, hours=None)
        self.worked(self.ann, 30, month=11)
        self.worked(self.bob, 2)
        self.hr()
        self.login_as(User.objects.get(username="hr"), "view_all_attendance")
        box = self.client.get(reverse("hrd:payslip_attendance"), {"employee": self.ann.pk, "month": "2026-12"})
        self.assertContains(box, "3 days, 15.50 hours")
        self.assertContains(box, "1 missing a check-out")
        self.assertNotContains(box, "<html")
        edit = self.client.get(reverse("hrd:payslip_edit", args=[self.slip().pk]))
        self.assertContains(edit, "3 days, 15.50 hours")

    def test_attendance_box_survives_a_form_error(self):
        self.worked(self.ann, 1)
        self.hr()
        self.login_as(User.objects.get(username="hr"), "view_all_attendance")
        page = self.client.post(reverse("hrd:payslip_create"), self.form(base_salary="-1"))
        self.assertContains(page, "Not saved")
        self.assertContains(page, "1 day, 8 hours")

    def test_attendance_box_with_nothing_or_nonsense_picked(self):
        self.hr()
        self.login_as(User.objects.get(username="hr"), "view_all_attendance")
        for query in ({}, {"employee": self.ann.pk, "month": "x"}, {"employee": "x", "month": "2026-12"}, {"employee": 99999, "month": "2026-12"}):
            with self.subTest(query=query):
                self.assertContains(self.client.get(reverse("hrd:payslip_attendance"), query), "Pick an employee")

    def test_attendance_box_needs_the_attendance_key(self):
        self.worked(self.ann, 1)
        self.hr()  # payslip keys only
        url = reverse("hrd:payslip_attendance")
        self.assertEqual(self.client.get(url, {"employee": self.ann.pk, "month": "2026-12"}).status_code, 403)
        edit = self.client.get(reverse("hrd:payslip_edit", args=[self.slip().pk]))
        self.assertEqual(edit.status_code, 200)
        self.assertNotContains(edit, "payslip-attendance")

    # --- dashboard
    def test_dashboard_counts_drafts_for_those_who_can_publish(self):
        self.slip(self.ann)
        self.slip(self.ann, month=date(2026, 11, 1))
        self.slip(self.bob, status="published")
        boss = User.objects.create_user("boss", password="x")
        boss.user_permissions.add(Permission.objects.get(codename="access_hrd"))
        self.login_as(boss, "view_employee")
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "to publish")
        self.login_as(boss, "change_payslip")
        self.assertContains(self.client.get(reverse("core:dashboard")), "draft payslips to publish")
        self.assertEqual([line["count"] for line in self.client.get(reverse("core:dashboard")).context["todo"]], [2])

    # --- employee side
    def test_employee_sees_own_published_payslip_only(self):
        mine = self.slip(self.ann, status="published")
        self.slip(self.ann, status="draft", month=date(2026, 11, 1))
        self.slip(self.bob, status="published")
        self.login_as(self.ann)
        response = self.client.get(reverse("hrd:my_payslips"))
        self.assertContains(response, "December 2026")
        self.assertNotContains(response, "November 2026")
        self.assertEqual(list(response.context["slips"]), [mine])
        self.assertEqual(self.client.get(reverse("hrd:payslip_detail", args=[mine.pk])).status_code, 200)

    def test_employee_gets_404_for_a_draft_or_someone_elses(self):
        draft = self.slip(self.ann, status="draft")
        others = self.slip(self.bob, status="published")
        self.login_as(self.ann)
        self.assertEqual(self.client.get(reverse("hrd:payslip_detail", args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("hrd:payslip_detail", args=[others.pk])).status_code, 404)

    def test_hr_can_open_any_payslip_including_drafts(self):
        self.hr()
        draft = self.slip(self.ann, status="draft")
        self.assertEqual(self.client.get(reverse("hrd:payslip_detail", args=[draft.pk])).status_code, 200)

    def test_login_without_employee_record_sees_nothing(self):
        slip = self.slip(status="published")
        self.login_as(User.objects.create_user("ghost", password="x"))
        self.assertEqual(self.client.get(reverse("hrd:my_payslips")).status_code, 200)
        self.assertEqual(self.client.get(reverse("hrd:payslip_detail", args=[slip.pk])).status_code, 404)

    def test_only_hr_manager_and_super_admin_hold_the_salary_keys(self):
        from django.core.management import call_command
        call_command("seed_roles")
        holders = {
            g.name for g in Group.objects.all()
            if g.permissions.filter(codename__in=["view_all_payslips", "add_payslip", "change_payslip", "delete_payslip"]).exists()
        }
        self.assertEqual(holders, {"HR Manager", "Super Admin"})


class JobOpeningTests(HrdTestCase):
    def setUp(self):
        self.ops = Department.objects.create(name="Operations")
        self.clerk = Position.objects.create(title="Clerk", department=self.ops)
        self.driver = Position.objects.create(title="Driver", department=Department.objects.create(name="Logistics"))

    def opening(self, position=None, **extra):
        return JobOpening.objects.create(position=position or self.clerk, **extra)

    def form(self, **extra):
        data = {"position": self.clerk.pk, "headcount": "2", "description": "", "status": "open", "opened_on": "2026-12-21"}
        data.update(extra)
        return data

    def test_text_shows_title_and_readable_status(self):
        self.assertEqual(str(self.opening(status="on_hold")), "Clerk (On hold)")

    def test_a_position_with_an_opening_cannot_be_deleted(self):
        self.opening()
        with self.assertRaises(ProtectedError):
            self.clerk.delete()

    def test_create_and_edit(self):
        self.login_with("view_jobopening", "add_jobopening", "change_jobopening")
        self.assertRedirects(self.client.post(reverse("hrd:opening_create"), self.form()), reverse("hrd:opening_list"))
        opening = JobOpening.objects.get()
        self.assertEqual((opening.headcount, opening.status, opening.opened_on), (2, "open", date(2026, 12, 21)))
        self.client.post(reverse("hrd:opening_edit", args=[opening.pk]), self.form(status="closed"))
        opening.refresh_from_db()
        self.assertEqual(opening.status, "closed")
        self.assertEqual(
            set(AuditLog.objects.filter(model_name="JobOpening").values_list("action", flat=True)), {"created", "updated"})

    def test_at_least_one_person_is_needed(self):
        self.login_with("add_jobopening")
        response = self.client.post(reverse("hrd:opening_create"), self.form(headcount="0"))
        self.assertContains(response, "Not saved")
        self.assertFalse(JobOpening.objects.exists())

    def test_retired_position_only_stays_on_openings_that_already_use_it(self):
        opening = self.opening()
        self.clerk.is_active = False
        self.clerk.save()
        self.login_with("view_jobopening", "add_jobopening", "change_jobopening")
        self.assertContains(self.client.post(reverse("hrd:opening_create"), self.form()), "Not saved")
        self.assertEqual(JobOpening.objects.count(), 1)
        self.client.post(reverse("hrd:opening_edit", args=[opening.pk]), self.form(headcount="5"))
        opening.refresh_from_db()
        self.assertEqual(opening.headcount, 5)

    def test_search_and_status_filter(self):
        clerk, driver = self.opening(), self.opening(self.driver, status="closed")
        self.login_with("view_jobopening")
        for query, expected in (
            ({}, {clerk, driver}), ({"q": "driv"}, {driver}), ({"q": "operat"}, {clerk}),
            ({"status": "closed"}, {driver}), ({"status": "nonsense"}, {clerk, driver}),
        ):
            with self.subTest(query=query):
                page = self.client.get(reverse("hrd:opening_list"), query)
                self.assertEqual(set(page.context["openings"]), expected)

    def test_each_screen_needs_its_key(self):
        opening = self.opening()
        edit = reverse("hrd:opening_edit", args=[opening.pk])
        self.login_with()
        self.assertEqual(self.client.get(reverse("hrd:opening_list")).status_code, 403)
        User.objects.get(username="u").user_permissions.add(Permission.objects.get(codename="view_jobopening"))
        page = self.client.get(reverse("hrd:opening_list"))
        self.assertContains(page, "Clerk")
        self.assertNotContains(page, "New opening")
        self.assertNotContains(page, edit)
        self.assertEqual(self.client.post(reverse("hrd:opening_create"), self.form()).status_code, 403)
        self.assertEqual(self.client.post(edit, self.form(status="closed")).status_code, 403)
        opening.refresh_from_db()
        self.assertEqual(opening.status, "open")

    def test_roles_hr_edits_others_only_view_or_nothing(self):
        from django.core.management import call_command
        call_command("seed_roles", verbosity=0)
        def holders(key):
            return set(Group.objects.filter(permissions__codename=key).values_list("name", flat=True))
        self.assertEqual(holders("change_jobopening"), {"Super Admin", "HR Manager", "HR Staff"})
        self.assertEqual(holders("view_jobopening"), {"Super Admin", "HR Manager", "HR Staff", "Company Admin", "Finance"})


class CandidateTests(HrdTestCase):
    HR = ("view_jobopening", "change_jobopening", "view_candidate", "add_candidate", "change_candidate")

    def setUp(self):
        self.position = Position.objects.create(title="Clerk", department=Department.objects.create(name="Ops"))
        self.opening = JobOpening.objects.create(position=self.position, headcount=1, description="Night shift")
        self.ann = self.candidate("ann")
        self.page = reverse("hrd:opening_detail", args=[self.opening.pk])
        self.add = reverse("hrd:candidate_create", args=[self.opening.pk])

    def candidate(self, name, stage="applied", opening=None):
        return Candidate.objects.create(
            opening=opening or self.opening, first_name=name.title(), last_name="Lee",
            email=f"{name}@example.com", stage=stage,
        )

    def form(self, **extra):
        data = {"first_name": "Bob", "last_name": "", "email": "bob@example.com", "phone": "", "applied_on": "2026-12-20", "note": ""}
        data.update(extra)
        return data

    def move(self, candidate, stage):
        return self.client.post(reverse("hrd:candidate_move", args=[candidate.pk]), {"stage": stage}, follow=True)

    def close(self):
        self.opening.status = "closed"
        self.opening.save()

    # --- stages
    def test_only_the_listed_moves_are_allowed(self):
        allowed = {
            ("applied", "interview"), ("applied", "rejected"), ("interview", "offer"), ("interview", "rejected"),
            ("offer", "hired"), ("offer", "rejected"), ("hired", "offer"), ("rejected", "applied"),
        }
        for start in Candidate.Stage.values:
            for target in [*Candidate.Stage.values, "", "nonsense"]:
                with self.subTest(start=start, target=target):
                    Candidate.objects.filter(pk=self.ann.pk).update(stage=start)
                    if (start, target) in allowed:
                        move_candidate(self.ann.pk, target)
                    else:
                        with self.assertRaises(CandidateRefused):
                            move_candidate(self.ann.pk, target)
                    self.ann.refresh_from_db()
                    self.assertEqual(self.ann.stage, target if (start, target) in allowed else start)

    def test_cannot_hire_more_people_than_needed(self):
        other = JobOpening.objects.create(position=self.position)
        self.candidate("zed", stage="hired", opening=other)  # another opening's hire does not count
        bob = self.candidate("bob", stage="offer")
        Candidate.objects.filter(pk=self.ann.pk).update(stage="offer")
        move_candidate(self.ann.pk, "hired")
        with self.assertRaises(CandidateRefused):
            move_candidate(bob.pk, "hired")
        bob.refresh_from_db()
        self.assertEqual(bob.stage, "offer")

    def test_people_needed_cannot_drop_below_people_hired(self):
        self.opening.headcount = 2
        self.opening.save()
        self.candidate("bob", stage="hired")
        self.candidate("cat", stage="hired")
        self.login_with(*self.HR)
        url = reverse("hrd:opening_edit", args=[self.opening.pk])
        data = {"position": self.position.pk, "headcount": "1", "status": "open", "opened_on": "2026-12-21"}
        self.assertContains(self.client.post(url, data), "2 already hired")
        self.assertEqual(self.client.post(url, {**data, "headcount": "2"}).status_code, 302)

    def test_closed_opening_takes_no_candidates_and_no_moves(self):
        self.close()
        self.login_with(*self.HR)
        self.client.post(self.add, self.form())
        self.assertEqual(Candidate.objects.count(), 1)
        self.assertContains(self.move(self.ann, "interview"), "This opening is closed")
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.stage, "applied")
        page = self.client.get(self.page)
        self.assertNotContains(page, "Add candidate")
        self.assertNotContains(page, "Reject</button>")

    # --- screens
    def test_add_edit_and_move(self):
        self.login_with(*self.HR)
        self.assertRedirects(self.client.post(self.add, self.form(stage="hired")), self.page)
        bob = Candidate.objects.get(email="bob@example.com")
        self.assertEqual((bob.opening, bob.stage, bob.full_name), (self.opening, "applied", "Bob"))
        self.client.post(reverse("hrd:candidate_edit", args=[bob.pk]), self.form(phone="123", stage="hired"))
        bob.refresh_from_db()
        self.assertEqual((bob.phone, bob.stage), ("123", "applied"))
        self.assertContains(self.move(bob, "interview"), "Bob: Interview.")
        self.assertEqual(
            set(AuditLog.objects.filter(model_name="Candidate").values_list("action", flat=True)), {"created", "updated"})

    def test_same_email_only_once_per_opening(self):
        self.login_with(*self.HR)
        self.assertContains(self.client.post(self.add, self.form(email="ANN@example.com")), "already applied")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Candidate.objects.create(opening=self.opening, first_name="A", email="Ann@Example.com")
        # Editing yourself is fine, and so is applying for a different opening.
        edit = reverse("hrd:candidate_edit", args=[self.ann.pk])
        self.assertEqual(self.client.post(edit, self.form(email="ann@example.com")).status_code, 302)
        other = JobOpening.objects.create(position=self.position)
        self.client.post(reverse("hrd:candidate_create", args=[other.pk]), self.form(email="ann@example.com"))
        self.assertEqual(other.candidates.count(), 1)

    def test_stage_filter_and_counts(self):
        bob = self.candidate("bob", stage="interview")
        self.login_with(*self.HR)
        page = self.client.get(self.page, {"stage": "interview"})
        self.assertEqual(list(page.context["candidates"]), [bob])
        self.assertContains(page, "All (2)")
        self.assertContains(page, "Interview (1)")
        self.assertEqual(len(self.client.get(self.page, {"stage": "x"}).context["candidates"]), 2)

    # --- who may see what
    def test_opening_viewers_do_not_see_candidates(self):
        self.login_with("view_jobopening")
        page = self.client.get(self.page)
        self.assertContains(page, "Night shift")
        self.assertNotIn("candidates", page.context)
        self.assertNotContains(page, "ann@example.com")
        self.assertNotContains(page, "Add candidate")

    def test_each_action_needs_its_key(self):
        self.login_with("view_jobopening", "view_candidate")
        self.assertContains(self.client.get(self.page), "ann@example.com")
        self.assertNotContains(self.client.get(self.page), "Reject</button>")
        self.assertEqual(self.client.post(self.add, self.form()).status_code, 403)
        self.assertEqual(self.client.get(reverse("hrd:candidate_edit", args=[self.ann.pk])).status_code, 403)
        self.assertEqual(self.move(self.ann, "interview").status_code, 403)
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.stage, "applied")

    def test_opening_page_needs_the_opening_key(self):
        self.login_with("view_candidate")
        self.assertEqual(self.client.get(self.page).status_code, 403)

    def test_moves_are_post_only(self):
        self.login_with(*self.HR)
        self.assertEqual(self.client.get(reverse("hrd:candidate_move", args=[self.ann.pk])).status_code, 405)

    def test_only_hr_roles_hold_candidate_keys_and_nobody_deletes(self):
        from django.core.management import call_command
        call_command("seed_roles", verbosity=0)
        for action in ("view", "add", "change"):
            holders = set(Group.objects.filter(permissions__codename=f"{action}_candidate").values_list("name", flat=True))
            self.assertEqual(holders, {"Super Admin", "HR Manager", "HR Staff"})
        self.assertFalse(Group.objects.filter(permissions__codename="delete_candidate").exists())


class CandidateToEmployeeTests(HrdTestCase):
    HR = ("view_jobopening", "view_candidate", "change_candidate", "add_employee", "view_employee")

    def setUp(self):
        self.position = Position.objects.create(title="Clerk", department=Department.objects.create(name="Ops"))
        self.opening = JobOpening.objects.create(position=self.position)
        self.ann = Candidate.objects.create(
            opening=self.opening, first_name="Ann", last_name="Lee", email="ann@example.com", phone="123", stage="hired",
        )
        self.page = reverse("hrd:opening_detail", args=[self.opening.pk])
        self.url = f'{reverse("hrd:employee_create")}?candidate={self.ann.pk}'

    def form(self, **extra):
        data = {
            "employee_number": "E1", "first_name": "Ann", "last_name": "Lee", "email": "ann@example.com", "phone": "123",
            "department": self.position.department_id, "position": self.position.pk,
            "hire_date": "2027-01-04", "status": "probation",
        }
        data.update(extra)
        return data

    def test_form_is_prefilled_and_saving_links_the_two(self):
        self.login_with(*self.HR)
        self.assertContains(self.client.get(self.page), "Create employee")
        form = self.client.get(self.url).context["form"]
        for field, value in (
            ("first_name", "Ann"), ("last_name", "Lee"), ("email", "ann@example.com"), ("phone", "123"),
            ("department", self.position.department_id), ("position", self.position.pk),
        ):
            self.assertEqual(form[field].value(), value, field)
        self.assertIn(self.position, form.fields["position"].queryset)
        self.assertEqual(self.client.post(self.url, self.form()).status_code, 302)
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.employee, Employee.objects.get(employee_number="E1"))
        page = self.client.get(self.page)
        self.assertContains(page, "E1</a>")
        self.assertNotContains(page, "Create employee")
        self.assertNotContains(page, "Undo hire")

    def test_works_after_the_opening_is_closed(self):
        self.opening.status = "closed"
        self.opening.save()
        self.login_with(*self.HR)
        self.assertContains(self.client.get(self.page), "Create employee")
        self.client.post(self.url, self.form())
        self.assertEqual(Employee.objects.count(), 1)

    def test_only_a_hired_candidate_and_only_once(self):
        self.login_with(*self.HR)
        for stage in ("applied", "interview", "offer", "rejected"):
            Candidate.objects.filter(pk=self.ann.pk).update(stage=stage)
            self.assertRedirects(self.client.post(self.url, self.form()), self.page)
            self.assertFalse(Employee.objects.exists(), stage)
        Candidate.objects.filter(pk=self.ann.pk).update(stage="hired")
        self.client.post(self.url, self.form())
        self.assertRedirects(self.client.post(self.url, self.form(employee_number="E2", email="x@example.com")), self.page)
        self.assertEqual(Employee.objects.count(), 1)

    def test_a_refused_link_does_not_leave_an_employee_behind(self):
        """Two HR people press Save together: the check inside the lock stops the second one."""
        Candidate.objects.filter(pk=self.ann.pk).update(stage="offer")
        self.login_with(*self.HR)
        with mock.patch("apps.hrd.views.check_can_become_employee"):  # the first check passed a moment ago
            self.assertRedirects(self.client.post(self.url, self.form()), self.page)
        self.assertFalse(Employee.objects.exists())

    def test_hire_cannot_be_undone_once_there_is_an_employee(self):
        self.login_with(*self.HR)
        self.client.post(self.url, self.form())
        with self.assertRaises(CandidateRefused):
            move_candidate(self.ann.pk, "offer")
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.stage, "hired")

    def test_form_errors_link_nothing(self):
        self.login_with(*self.HR)
        self.assertContains(self.client.post(self.url, self.form(hire_date="")), "Not saved")
        self.ann.refresh_from_db()
        self.assertIsNone(self.ann.employee)

    def test_needs_both_keys_and_a_real_candidate(self):
        self.login_with("add_employee", "view_jobopening", "view_candidate")
        self.assertEqual(self.client.get(self.url).status_code, 403)
        user = User.objects.get(username="u")
        user.user_permissions.add(Permission.objects.get(codename="change_candidate"))
        for wrong in ("99999", "x", ""):
            self.assertEqual(self.client.get(reverse("hrd:employee_create"), {"candidate": wrong}).status_code, 404)
        user.user_permissions.remove(Permission.objects.get(codename="add_employee"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(self.page), "Create employee")


class HrNotificationTests(AttendanceTestCase):
    """The people a decision is about hear of it."""

    def setUp(self):
        super().setUp()
        self.boss = User.objects.create_superuser("boss", password="x")
        self.client.login(username="boss", password="x")

    def texts(self, employee):
        return list(employee.user.notifications.values_list("text", flat=True))

    def test_leave_decision_reaches_the_person_who_asked(self):
        annual = LeaveType.objects.create(name="Annual")
        for action, word in (("approve", "approved"), ("reject", "rejected")):
            with self.subTest(action=action):
                self.ann.user.notifications.all().delete()
                leave = LeaveRequest.objects.create(
                    employee=self.ann, leave_type=annual, start_date=date(2027, 1, 4), end_date=date(2027, 1, 8),
                )
                url = reverse("hrd:leave_review", args=[leave.pk])
                self.client.post(url, {"action": action})
                self.client.post(url, {"action": action})  # already decided: no second message
                self.assertEqual(self.texts(self.ann), [f"Your Annual from 04 Jan 2027 to 08 Jan 2027 was {word}."])
                self.assertEqual(self.ann.user.notifications.get().url, reverse("hrd:my_leave"))
        self.assertEqual(self.texts(self.bob), [])

    def test_published_payslip_is_announced_and_taken_back_with_it(self):
        slip = Payslip.objects.create(employee=self.ann, month=date(2026, 12, 1), base_salary=Decimal("1234"))
        november = Payslip.objects.create(employee=self.ann, month=date(2026, 11, 1), base_salary=Decimal("1234"))
        self.assertEqual(self.texts(self.ann), [])
        for pk in (november.pk, slip.pk):
            self.client.post(reverse("hrd:payslip_publish", args=[pk]))
        self.assertEqual(self.texts(self.ann), ["Your payslip for December 2026 is ready.", "Your payslip for November 2026 is ready."])
        self.assertEqual(self.ann.user.notifications.first().url, reverse("hrd:payslip_detail", args=[slip.pk]))
        self.client.post(reverse("hrd:payslip_unpublish", args=[slip.pk]))
        self.assertEqual(self.texts(self.ann), ["Your payslip for November 2026 is ready."])

    def test_employee_without_a_login_can_still_be_paid(self):
        self.ann.user = None
        self.ann.save()
        slip = Payslip.objects.create(employee=self.ann, month=date(2026, 12, 1), base_salary=Decimal("1"))
        for action in ("publish", "unpublish"):
            self.assertEqual(self.client.post(reverse(f"hrd:payslip_{action}", args=[slip.pk])).status_code, 302)


class LeaveRequestNotificationTests(HrdTestCase):
    """A new request reaches someone who can decide on it."""

    setUp = LeaveTests.setUp
    make_employee = LeaveTests.make_employee
    request_data = LeaveTests.request_data

    def ask(self, start="2026-03-03", end="2026-03-05"):
        self.client.login(username="ann", password="x")
        return self.client.post(reverse("hrd:leave_create"), self.request_data(start, end))

    def told(self):
        from apps.core.models import Notification
        return sorted(Notification.objects.values_list("recipient__username", flat=True))

    def approver(self, username, *, via_role=True, active=True):
        user = User.objects.create_user(username, password="x", is_active=active)
        key = Permission.objects.get(codename="approve_leaverequest")
        if via_role:
            group, _ = Group.objects.get_or_create(name="Approvers")
            group.permissions.add(key)
            user.groups.add(group)
        else:
            user.user_permissions.add(key)
        return user

    def test_the_manager_hears_about_it_and_hr_does_not(self):
        self.approver("hr")
        self.ask()
        self.assertEqual(self.told(), ["mgr"])
        from apps.core.models import Notification
        message = Notification.objects.get()
        self.assertEqual(message.text, "Ann Lee requested Annual from 03 Mar 2026 to 05 Mar 2026 (3 days).")
        self.assertEqual(message.url, reverse("hrd:leave_approvals"))

    def test_one_day_is_said_properly(self):
        self.ask("2026-03-03", "2026-03-03")
        self.assertIn("(1 day).", self.mgr_user.notifications.get().text)

    def test_without_a_manager_everyone_with_the_approver_key_hears(self):
        self.ann.manager = None
        self.ann.save()
        hr1 = self.approver("hr1")
        second_role = Group.objects.create(name="Also approvers")  # two roles with the key: still told once
        second_role.permissions.add(Permission.objects.get(codename="approve_leaverequest"))
        hr1.groups.add(second_role)
        self.approver("hr2", via_role=False)
        self.approver("gone", active=False)
        User.objects.create_superuser("root", password="x")
        User.objects.create_user("nokey", password="x")
        self.ask()
        self.assertEqual(self.told(), ["hr1", "hr2", "root"])

    def test_a_manager_who_cannot_log_in_is_skipped(self):
        self.approver("hr")
        for case in ("no login", "login switched off"):
            with self.subTest(case=case):
                LeaveRequest.objects.all().delete()
                if case == "no login":
                    self.mgr.user = None
                    self.mgr.save()
                else:
                    self.mgr.user = self.mgr_user
                    self.mgr.save()
                    self.mgr_user.is_active = False
                    self.mgr_user.save()
                self.ask()
                self.assertEqual(self.told(), ["hr"])
                from apps.core.models import Notification
                Notification.objects.all().delete()

    def test_an_approver_asking_for_themselves_is_not_told(self):
        self.ann.manager = None
        self.ann.save()
        key = Permission.objects.get(codename="approve_leaverequest")
        self.ann_user.user_permissions.add(key)
        self.approver("hr")
        self.ask()
        self.assertEqual(self.told(), ["hr"])

    def test_a_refused_request_tells_nobody(self):
        self.ask("2026-03-05", "2026-03-03")
        self.assertEqual(self.told(), [])


class CsvExportTests(AttendanceTestCase):
    def rows(self, response):
        from apps.core.tests import csv_rows
        return csv_rows(response)

    def test_employee_export_follows_the_filters_and_needs_the_key(self):
        self.person("cy", "E3", status="resigned")
        viewer = User.objects.create_user("viewer", password="x")
        self.client.login(username="viewer", password="x")
        self.assertEqual(self.client.get(reverse("hrd:employee_list"), {"export": "csv"}).status_code, 403)
        viewer.user_permissions.add(Permission.objects.get(codename="view_employee"))
        response = self.client.get(reverse("hrd:employee_list"), {"export": "csv", "status": "active"})
        self.assertIn('filename="employees-', response["Content-Disposition"])
        rows = self.rows(response)
        self.assertEqual(rows[0][0], "employee_number")
        self.assertEqual(sorted(r[0] for r in rows[1:]), ["E1", "E2"])
        self.assertNotContains(self.client.get(reverse("hrd:employee_list")), "Import CSV")

    def test_attendance_export_is_the_month_on_screen(self):
        check_in(self.ann, now=self.at(8, day=14))
        check_out(self.ann, now=self.at(16, 30, day=14))
        check_in(self.ann, now=self.at(8, day=15))
        Attendance.objects.create(employee=self.ann, work_date=date(2026, 11, 30), check_in=self.at(8, day=14))
        viewer = User.objects.create_user("viewer", password="x")
        viewer.user_permissions.add(Permission.objects.get(codename="view_all_attendance"))
        self.client.login(username="viewer", password="x")
        rows = self.rows(self.client.get(reverse("hrd:attendance_month"), {"month": "2026-12", "export": "csv"}))
        self.assertEqual(rows[0], ["employee_number", "name", "department", "days", "hours", "missing_check_out"])
        self.assertIn(["E1", "Ann Lee", "Ops", "2", "8.5", "1"], rows)
        self.assertIn(["E2", "Bob Lee", "Ops", "0", "0", "0"], rows)


class LoginTestCase(HrdTestCase):
    """Real roles, an HR Manager who is logged in, and Sam, an employee with a login."""

    def setUp(self):
        from django.core.management import call_command
        call_command("seed_roles", verbosity=0)
        dept = Department.objects.create(name="Sales")
        self.position = Position.objects.create(title="Rep", department=dept)
        self.dept = dept
        self.sam_user = User.objects.create_user("sam", password="x")
        self.sam_user.groups.add(Group.objects.get(name="Employee"))
        self.sam = self.make_employee("E1", "Sam", user=self.sam_user)
        self.hr = User.objects.create_user("hr", password="x")
        self.hr.groups.add(Group.objects.get(name="HR Manager"))
        self.client.login(username="hr", password="x")

    def make_employee(self, number, first, user=None):
        return Employee.objects.create(
            employee_number=number, first_name=first, last_name="Lee", email=f"{first.lower()}@example.com",
            department=self.dept, position=self.position, hire_date=date(2024, 1, 1), user=user,
        )


class LoginRoleTests(LoginTestCase):
    """HR changes a login's role from the employee page, and HR-made logins are temporary."""

    def change_role(self, employee, group_name):
        return self.client.post(
            reverse("hrd:employee_role", args=[employee.pk]),
            {"role": Group.objects.get(name=group_name).pk}, follow=True,
        )

    def roles_of(self, user):
        return set(user.groups.values_list("name", flat=True))

    def test_hr_changes_a_role_and_the_person_is_told(self):
        response = self.change_role(self.sam, "Sales Rep")
        self.assertContains(response, "Sam Lee now has the role Sales Rep.")
        self.assertEqual(self.roles_of(self.sam_user), {"Sales Rep"})  # replaced, not added
        self.assertTrue(self.sam_user.notifications.filter(text="Your role is now Sales Rep.").exists())
        self.assertTrue(AuditLog.objects.filter(model_name="User", object_id=str(self.sam_user.pk)).exists())

    def test_admin_roles_are_not_offered_and_are_refused(self):
        page = self.client.get(reverse("hrd:employee_detail", args=[self.sam.pk]))
        self.assertContains(page, "Change role")
        self.assertContains(page, "HR Staff")
        self.assertNotContains(page, ">Super Admin<")
        response = self.change_role(self.sam, "Super Admin")
        self.assertContains(response, "Pick a role from the list.")
        # The service refuses too, so code that skips the form cannot make admins either.
        from .services import RoleRefused, set_login_role
        with self.assertRaisesMessage(RoleRefused, "HR cannot give that role."):
            set_login_role(self.sam.pk, Group.objects.get(name="Super Admin"), by=self.hr)
        self.assertEqual(self.roles_of(self.sam_user), {"Employee"})

    def test_an_admins_role_is_left_to_admins(self):
        self.sam_user.groups.set([Group.objects.get(name="Super Admin")])
        page = self.client.get(reverse("hrd:employee_detail", args=[self.sam.pk]))
        self.assertNotContains(page, "Change role")
        self.assertContains(page, "Only an admin can change their role")
        response = self.change_role(self.sam, "Employee")
        self.assertContains(response, "Only an admin can change their role")
        self.assertEqual(self.roles_of(self.sam_user), {"Super Admin"})

    def test_a_superuser_counts_as_an_admin(self):
        self.sam_user.is_superuser = True
        self.sam_user.save()
        self.change_role(self.sam, "Sales Rep")
        self.assertEqual(self.roles_of(self.sam_user), {"Employee"})

    def test_nobody_changes_their_own_role(self):
        me = self.make_employee("E2", "Hana", user=self.hr)
        response = self.change_role(me, "HR Staff")
        self.assertContains(response, "You cannot change your own role.")
        self.assertEqual(self.roles_of(self.hr), {"HR Manager"})

    def test_employee_without_a_login(self):
        nobody = self.make_employee("E3", "Nia")
        self.assertNotContains(self.client.get(reverse("hrd:employee_detail", args=[nobody.pk])), "Change role")
        self.assertContains(self.change_role(nobody, "Employee"), "This employee has no login yet.")

    def test_needs_the_login_key_and_a_post(self):
        url = reverse("hrd:employee_role", args=[self.sam.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        staff = User.objects.create_user("staff", password="x")
        staff.groups.add(Group.objects.get(name="HR Staff"))  # sees employees, no login key
        self.client.login(username="staff", password="x")
        self.assertNotContains(self.client.get(reverse("hrd:employee_detail", args=[self.sam.pk])), "Change role")
        self.assertEqual(self.client.post(url, {"role": Group.objects.get(name="Sales Rep").pk}).status_code, 403)
        self.assertEqual(self.roles_of(self.sam_user), {"Employee"})

    def test_a_login_made_by_hr_must_choose_a_new_password(self):
        self.client.post(reverse("hrd:employee_create"), {
            "employee_number": "E9", "first_name": "Ann", "last_name": "Lee", "email": "ann@example.com",
            "phone": "", "department": self.dept.pk, "position": self.position.pk, "manager": "",
            "user": "", "hire_date": "2024-01-15", "status": "probation", "create_login": "on", "role": "",
        })
        ann = User.objects.get(username="ann")
        self.assertEqual(ann.temporary_password.set_by, self.hr)

    def test_hr_pages_ask_before_risky_actions(self):
        LeaveType.objects.create(name="Annual", days_per_year=12)
        LeaveRequest.objects.create(
            employee=self.sam, leave_type=LeaveType.objects.get(), start_date=date(2030, 1, 7), end_date=date(2030, 1, 8),
        )
        self.assertContains(self.client.get(reverse("hrd:leave_approvals")), 'data-confirm="Reject Sam Lee\'s leave?"')
        self.client.login(username="sam", password="x")
        self.assertContains(self.client.get(reverse("hrd:my_leave")), 'data-confirm="Cancel this leave request?"')


class LeaverLoginTests(LoginTestCase):
    """Someone who has left can no longer log in."""

    def save(self, employee, **changes):
        data = {
            "employee_number": employee.employee_number, "first_name": employee.first_name, "last_name": employee.last_name,
            "email": employee.email, "phone": "", "department": self.dept.pk, "position": self.position.pk, "manager": "",
            "user": employee.user_id or "", "hire_date": "2024-01-01", "status": employee.status,
        }
        return self.client.post(reverse("hrd:employee_edit", args=[employee.pk]), {**data, **changes}, follow=True)

    def is_on(self, user):
        user.refresh_from_db()
        return user.is_active

    def test_leaving_turns_the_login_off_and_ends_an_open_session(self):
        for status in ("resigned", "terminated"):
            with self.subTest(status=status):
                User.objects.filter(pk=self.sam_user.pk).update(is_active=True)
                Employee.objects.filter(pk=self.sam.pk).update(status="active")
                theirs = self.client_class()
                theirs.login(username="sam", password="x")
                response = self.save(self.sam, status=status)
                self.assertContains(response, "The login sam is now off.")
                self.assertContains(response, "(off)")
                self.assertFalse(self.is_on(self.sam_user))
                self.assertFalse(self.client_class().login(username="sam", password="x"))
                self.assertEqual(theirs.get(reverse("hrd:my_leave")).status_code, 302)  # back to the login page
        self.assertTrue(AuditLog.objects.filter(
            model_name="User", object_id=str(self.sam_user.pk), changes__is_active=["True", "False"]).exists())

    def test_other_changes_leave_the_login_on(self):
        self.save(self.sam, status="on_leave", phone="123")
        self.assertTrue(self.is_on(self.sam_user))

    def test_an_admins_login_is_left_to_admins(self):
        self.sam_user.groups.set([Group.objects.get(name="Super Admin")])
        self.assertContains(self.save(self.sam, status="terminated"), "still ON")
        self.assertTrue(self.is_on(self.sam_user))
        self.sam.refresh_from_db()
        self.assertEqual(self.sam.status, "terminated")  # the HR record itself is saved

    def test_hr_does_not_lock_themselves_out(self):
        me = self.make_employee("E2", "Hana", user=self.hr)
        self.assertContains(self.save(me, status="resigned"), "This is your own login")
        self.assertTrue(self.is_on(self.hr))

    def test_unlinking_the_login_in_the_same_save_is_no_way_around_it(self):
        self.save(self.sam, status="terminated", user="")
        self.assertFalse(self.is_on(self.sam_user))

    def test_coming_back_or_a_later_edit_does_not_decide_for_the_admin(self):
        self.save(self.sam, status="resigned")
        self.sam.refresh_from_db()
        self.assertContains(self.save(self.sam, status="active"), "The login sam is still off.")
        self.assertFalse(self.is_on(self.sam_user))
        self.save(self.sam, status="resigned")
        User.objects.filter(pk=self.sam_user.pk).update(is_active=True)  # an admin turned it on, on purpose
        self.sam.refresh_from_db()
        self.save(self.sam, phone="123")
        self.assertTrue(self.is_on(self.sam_user))

    def test_adding_someone_who_already_left(self):
        old = User.objects.create_user("old", password="x")
        data = {
            "employee_number": "E8", "first_name": "Old", "last_name": "Lee", "email": "old@example.com",
            "department": self.dept.pk, "position": self.position.pk, "hire_date": "2020-01-01", "status": "resigned",
        }
        url = reverse("hrd:employee_create")
        self.assertContains(self.client.post(url, {**data, "create_login": "on"}), "Someone who has left cannot get a login.")
        self.client.post(url, {**data, "user": old.pk})
        self.assertEqual(Employee.objects.get(employee_number="E8").user, old)
        self.assertFalse(self.is_on(old))

    def test_updating_turns_off_logins_of_people_who_left_earlier(self):
        import importlib
        from django.apps import apps
        boss = User.objects.create_user("boss", password="x")
        boss.groups.add(Group.objects.get(name="Super Admin"))
        self.make_employee("E4", "Boss", user=boss)
        hana = self.make_employee("E2", "Hana", user=self.hr)
        Employee.objects.exclude(pk=hana.pk).update(status="terminated")
        importlib.import_module("apps.hrd.migrations.0015_turn_off_leaver_logins").turn_off_leaver_logins(apps, None)
        self.assertEqual([self.is_on(u) for u in (self.sam_user, boss, self.hr)], [False, True, True])


class LeaveDecisionTests(LoginTestCase):
    """Approved leave can be taken back by HR, and one decision never overwrites another."""

    def setUp(self):
        super().setUp()
        self.annual = LeaveType.objects.create(name="Annual", days_per_year=12)
        self.leave = self.book(self.sam)

    def book(self, employee, status="approved"):
        year = timezone.localdate().year
        return LeaveRequest.objects.create(
            employee=employee, leave_type=self.annual, status=status, start_date=date(year, 3, 2), end_date=date(year, 3, 4),
        )

    def cancel(self, leave=None, reason="Project moved", client=None):
        url = reverse("hrd:leave_cancel_approved", args=[(leave or self.leave).pk])
        return (client or self.client).post(url, {"reason": reason}, follow=True)

    def status(self, leave=None):
        return LeaveRequest.objects.get(pk=(leave or self.leave).pk).status

    def as_user(self, user):
        client = self.client_class()
        client.force_login(user)
        return client

    def test_hr_cancels_approved_leave_and_the_days_come_back(self):
        sam = self.as_user(self.sam_user)
        left = lambda: sam.get(reverse("hrd:my_leave")).context["balances"][0]["left"]
        self.assertEqual(left(), 9)
        self.assertContains(self.client.get(reverse("hrd:leave_all")), "Cancel leave")
        self.assertContains(self.cancel(), "leave is cancelled")
        self.leave.refresh_from_db()
        self.assertEqual((self.leave.status, self.leave.review_note, self.leave.reviewed_by), ("cancelled", "Project moved", self.hr))
        self.assertEqual(left(), 12)
        self.assertContains(sam.get(reverse("hrd:my_leave")), "Project moved")
        self.assertIn("was cancelled.", self.sam_user.notifications.get().text)

    def test_a_reason_is_required(self):
        self.assertContains(self.cancel(reason="  "), "Say why the leave is being cancelled.")
        self.assertEqual(self.status(), "approved")
        self.assertFalse(self.sam_user.notifications.exists())

    def test_only_the_approver_key_may_cancel_approved_leave(self):
        boss_user = User.objects.create_user("mgr", password="x")  # Sam's manager approves, but taking back is HR's job
        self.sam.manager = self.make_employee("E5", "Mia", user=boss_user)
        self.sam.save()
        staff = User.objects.create_user("staff", password="x")
        staff.groups.add(Group.objects.get(name="HR Staff"))
        for user in (self.sam_user, boss_user, staff):
            with self.subTest(user=user.username):
                self.assertEqual(self.cancel(client=self.as_user(user)).status_code, 403)
        self.assertNotContains(self.as_user(staff).get(reverse("hrd:leave_all")), "Cancel leave")
        self.assertEqual(self.client.get(reverse("hrd:leave_cancel_approved", args=[self.leave.pk])).status_code, 405)
        self.assertEqual(self.status(), "approved")

    def test_hr_cannot_cancel_their_own_unless_the_company_allows_it(self):
        mine = self.book(self.make_employee("E6", "Hana", user=self.hr))
        self.assertEqual(self.cancel(mine).status_code, 403)
        from apps.core.models import CompanyProfile
        company = CompanyProfile.load()
        company.allow_self_approval = True
        company.save()
        self.cancel(mine)
        self.assertEqual(self.status(mine), "cancelled")

    def test_only_approved_leave_can_be_cancelled_this_way(self):
        for status in ("pending", "rejected", "cancelled"):
            with self.subTest(status=status):
                LeaveRequest.objects.filter(pk=self.leave.pk).update(status=status)
                self.assertContains(self.cancel(), "Only approved leave can be cancelled here.")
                self.assertEqual(self.status(), status)

    def test_the_first_decision_stands(self):
        sam = self.as_user(self.sam_user)
        cancel_own = lambda: sam.post(reverse("hrd:leave_cancel", args=[self.leave.pk]), follow=True)
        review = lambda action: self.client.post(reverse("hrd:leave_review", args=[self.leave.pk]), {"action": action}, follow=True)
        self.assertContains(cancel_own(), "Ask HR to cancel it.")
        self.assertContains(review("reject"), "already approved")
        self.assertEqual(self.status(), "approved")
        LeaveRequest.objects.filter(pk=self.leave.pk).update(status="pending")
        self.assertContains(cancel_own(), "Request cancelled.")
        self.assertContains(review("approve"), "already cancelled")
        self.assertContains(cancel_own(), "already cancelled")
        self.assertEqual(self.status(), "cancelled")


class NetPayTests(LoginTestCase):
    """Net pay is never below zero."""

    def post(self, deductions, base="100"):
        return self.client.post(reverse("hrd:payslip_create"), {
            "employee": self.sam.pk, "month": "2026-12", "base_salary": base, "allowances": "20", "deductions": deductions, "note": "",
        })

    def test_deductions_cannot_be_more_than_the_pay(self):
        self.assertContains(self.post("120.01"), "Net pay cannot be below zero.")
        self.assertContains(self.post("10", base=""), "This field is required.")  # its own error, not a crash
        self.assertFalse(Payslip.objects.exists())
        self.post("120")  # exactly zero is allowed
        self.assertEqual(Payslip.objects.get().net, 0)

    def test_an_old_draft_below_zero_cannot_be_published(self):
        slip = Payslip.objects.create(employee=self.sam, month=date(2026, 12, 1), base_salary=100, deductions=500)
        page = self.client.post(reverse("hrd:payslip_publish", args=[slip.pk]), follow=True)
        self.assertContains(page, "Net pay is below zero.")
        slip.refresh_from_db()
        self.assertEqual(slip.status, "draft")


class PayslipPrivacyTests(LoginTestCase):
    """Pay stays out of the audit log, and the database itself refuses bad rows."""

    def test_audit_log_says_what_changed_but_never_the_pay(self):
        slip = Payslip.objects.create(
            employee=self.sam, month=date(2026, 12, 1), base_salary=Decimal("7654.32"),
            allowances=Decimal("6543.21"), deductions=Decimal("5432.10"), note="Bonus 4321.09",
        )
        slip.base_salary = Decimal("8765.43")
        slip.save()
        slip.delete()
        logs = AuditLog.objects.filter(model_name="Payslip").order_by("pk")
        self.assertEqual([log.action for log in logs], ["created", "updated", "deleted"])
        self.assertEqual(logs[1].changes, {"base_salary": ["***", "***"]})
        self.assertEqual(logs[0].changes["month"], [None, "2026-12-01"])  # the rest is still readable
        text = str([(log.changes, log.object_repr) for log in logs])
        for figure in ("7654.32", "6543.21", "5432.10", "4321.09", "8765.43"):
            self.assertNotIn(figure, text)

    def test_updating_hides_pay_in_old_entries_only(self):
        import importlib
        from django.apps import apps

        old = AuditLog.objects.create(action="updated", model_name="Payslip", object_id="1", object_repr="Sam 2026-11", changes={
            "base_salary": ["100.00", "200.00"], "note": ["", "Raise to 200"], "status": ["draft", "published"],
        })
        other = AuditLog.objects.create(action="updated", model_name="Attendance", object_id="1", object_repr="Sam", changes={"note": ["", "Late"]})
        when = old.timestamp
        importlib.import_module("apps.hrd.migrations.0018_hide_old_pay_in_audit_log").hide_old_pay(apps, None)
        old.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(old.changes, {
            "base_salary": ["***", "***"], "note": ["***", "***"], "status": ["draft", "published"],
        })
        self.assertEqual(old.timestamp, when)
        self.assertEqual(other.changes, {"note": ["", "Late"]})

    def test_database_refuses_another_day_and_negative_amounts(self):
        good = {"employee": self.sam, "month": date(2026, 12, 1), "base_salary": 100}
        for bad in ({"month": date(2026, 12, 15)}, {"base_salary": -1}, {"allowances": -1}, {"deductions": -1}):
            with self.subTest(bad=bad), self.assertRaises(IntegrityError), transaction.atomic():
                Payslip.objects.create(**{**good, **bad})
        Payslip.objects.create(**good)


class TooMuchLeaveTests(HrdTestCase):
    """HR decides per leave type: warn or block when someone asks for more days than they have left."""

    make_employee = LeaveTests.make_employee

    def setUp(self):
        LeaveTests.setUp(self)
        self.leave_type.days_per_year = 10
        self.leave_type.save()
        self.client.force_login(self.ann_user)

    def rule(self, value):
        LeaveType.objects.update(over_limit=value)

    def book(self, start, end, status="approved", **extra):
        return LeaveRequest.objects.create(**{
            "employee": self.ann, "leave_type": self.leave_type, "start_date": start, "end_date": end, "status": status, **extra,
        })

    def ask(self, start, end, **extra):
        data = {"leave_type": self.leave_type.pk, "start_date": start, "end_date": end, "reason": "", **extra}
        return self.client.post(reverse("hrd:leave_create"), data)

    def approve(self, leave):
        client = self.client_class()
        client.force_login(self.mgr_user)
        response = client.post(reverse("hrd:leave_review", args=[leave.pk]), {"action": "approve"}, follow=True)
        leave.refresh_from_db()
        return response

    def test_a_new_leave_type_warns(self):
        self.assertEqual(self.leave_type.over_limit, "warn")

    def test_exactly_what_is_left_is_fine(self):
        self.book(date(2026, 3, 1), date(2026, 3, 6))
        for value in ("warn", "block"):
            with self.subTest(rule=value):
                self.rule(value)
                self.assertEqual(self.ask("2026-05-01", "2026-05-04").status_code, 302)  # 6 + 4 = 10
                LeaveRequest.objects.filter(status="pending").delete()

    def test_warning_needs_a_tick_and_then_goes_through(self):
        self.assertNotContains(self.client.get(reverse("hrd:leave_create")), "Send it anyway")
        page = self.ask("2026-05-01", "2026-05-11")
        self.assertContains(page, "That is 11 days of Annual in 2026, with 10 left")
        self.assertContains(page, 'name="send_anyway"')
        self.assertFalse(LeaveRequest.objects.exists())
        self.assertEqual(self.ask("2026-05-01", "2026-05-11", send_anyway="on").status_code, 302)
        self.assertEqual(self.approve(LeaveRequest.objects.get()).status_code, 200)
        self.assertEqual(LeaveRequest.objects.get().status, "approved")

    def test_another_mistake_does_not_bring_up_the_box(self):
        self.assertNotContains(self.ask("2026-05-04", "2026-05-01"), "Send it anyway")

    def test_block_cannot_be_ticked_away(self):
        self.rule("block")
        page = self.ask("2026-05-01", "2026-05-11", send_anyway="on")
        self.assertContains(page, "Choose fewer days or ask HR.")
        self.assertNotContains(page, 'name="send_anyway"')
        self.assertFalse(LeaveRequest.objects.exists())

    def test_waiting_requests_count_but_refused_and_other_leave_does_not(self):
        self.rule("block")
        sick = LeaveType.objects.create(name="Sick", days_per_year=10)
        for status in ("rejected", "cancelled"):
            self.book(date(2026, 1, 1), date(2026, 1, 9), status)
        self.book(date(2026, 2, 1), date(2026, 2, 9), leave_type=sick)
        self.book(date(2026, 2, 1), date(2026, 2, 9), employee=self.mgr)
        self.assertEqual(self.ask("2026-05-01", "2026-05-06").status_code, 302)
        self.assertContains(self.ask("2026-06-01", "2026-06-05"), "5 days of Annual in 2026, with 4 left")

    def test_new_year_starts_with_a_full_allowance(self):
        self.rule("block")
        self.book(date(2026, 3, 1), date(2026, 3, 8))
        self.assertContains(self.ask("2026-12-30", "2027-01-11"), "11 days of Annual in 2027, with 10 left")
        self.assertEqual(self.ask("2026-12-30", "2027-01-10").status_code, 302)  # 2 days in 2026, 10 in 2027
        self.assertContains(self.ask("2027-02-01", "2027-02-01"), "1 day of Annual in 2027, with 0 left")

    def test_blocked_leave_cannot_be_approved_either(self):
        # Both were asked for while the type only warned.
        first = self.book(date(2026, 5, 1), date(2026, 5, 6), "pending")
        second = self.book(date(2026, 6, 1), date(2026, 6, 6), "pending")
        self.rule("block")
        self.approve(first)
        self.assertEqual(first.status, "approved")
        self.assertContains(self.approve(second), "Not approved: that is 6 days of Annual in 2026, with 4 left")
        self.assertEqual(second.status, "pending")
        client = self.client_class()
        client.force_login(self.mgr_user)
        client.post(reverse("hrd:leave_review", args=[second.pk]), {"action": "reject"})
        second.refresh_from_db()
        self.assertEqual(second.status, "rejected")

    def test_the_approver_sees_who_goes_over(self):
        self.book(date(2026, 3, 1), date(2026, 3, 6))
        self.book(date(2026, 5, 1), date(2026, 5, 4), "pending")
        self.client.force_login(self.mgr_user)
        self.assertNotContains(self.client.get(reverse("hrd:leave_approvals")), "More than allowed")
        self.book(date(2026, 6, 1), date(2026, 6, 5), "pending")
        self.assertContains(self.client.get(reverse("hrd:leave_approvals")), "More than allowed: 5 days of Annual in 2026, with 4 left", count=1)

    def test_my_leave_counts_per_year_and_shows_what_waits(self):
        year = timezone.localdate().year
        self.book(date(year - 1, 12, 30), date(year, 1, 3))
        self.book(date(year, 12, 31), date(year + 1, 1, 5), "pending")
        page = self.client.get(reverse("hrd:my_leave"))
        row = page.context["balances"][0]
        self.assertEqual((row["used"], row["waiting"], row["left"]), (3, 1, 7))
        self.assertContains(page, "3 used this year, 1 waiting for approval")

    def test_hr_sets_it_and_others_cannot(self):
        url = reverse("hrd:leavetype_edit", args=[self.leave_type.pk])
        data = {"name": "Annual", "days_per_year": 10, "over_limit": "block", "is_paid": "on", "is_active": "on"}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        call_command("seed_roles", stdout=StringIO())
        hr = User.objects.create_user("hrm", password="x")
        hr.groups.add(Group.objects.get(name="HR Manager"))
        self.client.force_login(hr)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.leave_type.refresh_from_db()
        self.assertEqual(self.leave_type.over_limit, "block")
        self.assertContains(self.client.get(reverse("hrd:leavetype_list")), "Blocked")
