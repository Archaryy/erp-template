from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog

from .models import Department


class DepartmentTests(TestCase):
    def login_with(self, *codenames):
        user = User.objects.create_user("u", password="x")
        for codename in codenames:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label="hrd", codename=codename)
            )
        self.client.login(username="u", password="x")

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