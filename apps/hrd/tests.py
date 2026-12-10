from django.contrib.auth.models import Permission, User
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog

from .models import Department, Position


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