from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog

from .models import Contact, Customer

REP_KEYS = [
    "view_customer", "add_customer", "change_customer",
    "view_contact", "add_contact", "change_contact",
]
MANAGER_KEYS = REP_KEYS + ["view_all_customer"]


class SalesTestCase(TestCase):
    def make_user(self, username, keys):
        user = User.objects.create_user(username, password="x")
        for codename in keys:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label="sales", codename=codename)
            )
        return user

    def login(self, username):
        self.client.login(username=username, password="x")

    def setUp(self):
        self.rep1 = self.make_user("rep1", REP_KEYS)
        self.rep2 = self.make_user("rep2", REP_KEYS)
        self.boss = self.make_user("boss", MANAGER_KEYS)
        self.acme = Customer.objects.create(name="Acme Corp", owner=self.rep1)
        self.globex = Customer.objects.create(name="Globex Ltd", owner=self.rep2)

    def customer_data(self, **overrides):
        data = {
            "name": "NewCo", "industry": "", "email": "", "phone": "",
            "website": "", "address": "", "status": "prospect",
        }
        data.update(overrides)
        return data

    def contact_data(self, customer, **overrides):
        data = {
            "customer": customer.pk, "first_name": "Jo", "last_name": "Lee",
            "job_title": "", "email": "", "phone": "", "is_primary": "on",
        }
        data.update(overrides)
        return data


class CustomerAccessTests(SalesTestCase):
    def test_no_key_gets_403(self):
        User.objects.create_user("nobody", password="x")
        self.login("nobody")
        self.assertEqual(self.client.get(reverse("sales:customer_list")).status_code, 403)

    def test_rep_sees_only_own_customers(self):
        self.login("rep1")
        response = self.client.get(reverse("sales:customer_list"))
        self.assertContains(response, "Acme Corp")
        self.assertNotContains(response, "Globex Ltd")

    def test_manager_sees_everyone(self):
        self.login("boss")
        response = self.client.get(reverse("sales:customer_list"))
        self.assertContains(response, "Acme Corp")
        self.assertContains(response, "Globex Ltd")

    def test_rep_cannot_open_or_edit_someone_elses_customer(self):
        self.login("rep1")
        self.assertEqual(
            self.client.get(reverse("sales:customer_detail", args=[self.globex.pk])).status_code, 404
        )
        self.assertEqual(
            self.client.get(reverse("sales:customer_edit", args=[self.globex.pk])).status_code, 404
        )
        self.login("boss")
        self.assertEqual(
            self.client.get(reverse("sales:customer_detail", args=[self.globex.pk])).status_code, 200
        )

    def test_search_filters_the_list(self):
        self.login("boss")
        response = self.client.get(reverse("sales:customer_list"), {"q": "acme"})
        self.assertContains(response, "Acme Corp")
        self.assertNotContains(response, "Globex Ltd")


class CustomerOwnershipTests(SalesTestCase):
    def test_rep_created_customer_belongs_to_them_even_if_owner_is_posted(self):
        self.login("rep1")
        response = self.client.post(
            reverse("sales:customer_create"),
            self.customer_data(owner=self.rep2.pk),  # a rep can't hand customers around
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Customer.objects.get(name="NewCo").owner, self.rep1)

    def test_manager_can_assign_owner(self):
        self.login("boss")
        self.client.post(
            reverse("sales:customer_create"), self.customer_data(owner=self.rep2.pk)
        )
        self.assertEqual(Customer.objects.get(name="NewCo").owner, self.rep2)

    def test_rep_edit_keeps_the_owner(self):
        self.login("rep1")
        self.client.post(
            reverse("sales:customer_edit", args=[self.acme.pk]),
            self.customer_data(name="Acme Renamed", owner=self.rep2.pk),
        )
        self.acme.refresh_from_db()
        self.assertEqual(self.acme.name, "Acme Renamed")
        self.assertEqual(self.acme.owner, self.rep1)

    def test_creating_a_customer_is_audited(self):
        self.login("rep1")
        self.client.post(reverse("sales:customer_create"), self.customer_data())
        log = AuditLog.objects.get(model_name="Customer", action="created", object_repr="NewCo")
        self.assertEqual(log.user, self.rep1)


class ContactTests(SalesTestCase):
    def test_rep_can_add_contact_to_own_customer(self):
        self.login("rep1")
        response = self.client.post(
            reverse("sales:contact_create"), self.contact_data(self.acme)
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.acme.contacts.count(), 1)

    def test_rep_cannot_add_contact_to_someone_elses_customer(self):
        self.login("rep1")
        response = self.client.post(
            reverse("sales:contact_create"), self.contact_data(self.globex)
        )
        self.assertEqual(response.status_code, 200)  # rejected: not a valid choice
        self.assertFalse(Contact.objects.exists())

    def test_rep_cannot_edit_contact_of_someone_elses_customer(self):
        contact = Contact.objects.create(customer=self.globex, first_name="Al", last_name="Ng")
        self.login("rep1")
        response = self.client.get(reverse("sales:contact_edit", args=[contact.pk]))
        self.assertEqual(response.status_code, 404)

    def test_second_primary_contact_replaces_the_first(self):
        first = Contact.objects.create(
            customer=self.acme, first_name="Al", last_name="Ng", is_primary=True
        )
        self.login("rep1")
        self.client.post(
            reverse("sales:contact_create"),
            self.contact_data(self.acme, first_name="Bea"),
        )
        first.refresh_from_db()
        self.assertFalse(first.is_primary)
        self.assertTrue(Contact.objects.get(first_name="Bea").is_primary)


class DashboardTests(SalesTestCase):
    def test_rep_dashboard_counts_only_their_prospects(self):
        self.rep1.user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_sales")
        )
        self.login("rep1")
        response = self.client.get(reverse("core:dashboard"))
        self.assertContains(response, "1 prospects (yours)")
