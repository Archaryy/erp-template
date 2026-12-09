from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from .models import CompanyProfile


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
            "timezone": "Asia/Jakarta",
            "fiscal_year_start_month": 1,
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