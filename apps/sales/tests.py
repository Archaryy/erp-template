from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from decimal import Decimal
from unittest import mock
from apps.core.models import AuditLog

from .models import Contact, Customer, Product, Lead, Opportunity
from .services import convert_lead

REP_KEYS = [
    "view_customer", "add_customer", "change_customer",
    "view_contact", "add_contact", "change_contact",
    "view_lead", "add_lead", "change_lead",
    "view_opportunity", "add_opportunity", "change_opportunity",
]
MANAGER_KEYS = REP_KEYS + ["view_all_customer", "view_all_lead", "view_all_opportunity"]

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

class ProductTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.viewer = self.make_user("viewer", ["view_product"])
        self.editor = self.make_user("editor", ["view_product", "add_product", "change_product"])
        Product.objects.create(sku="A-1", name="Widget", unit_price="19.99")
        Product.objects.create(sku="B-2", name="Retired Gadget", unit_price="5.00", is_active=False)

    def product_data(self, **overrides):
        data = {
            "sku": "C-3", "name": "Gizmo", "category": "", "description": "",
            "unit": "pcs", "unit_price": "10.50", "is_active": "on",
        }
        data.update(overrides)
        return data

    def test_no_key_gets_403(self):
        User.objects.create_user("nobody", password="x")
        self.login("nobody")
        self.assertEqual(self.client.get(reverse("sales:product_list")).status_code, 403)

    def test_viewer_sees_only_products_on_sale_and_cannot_edit(self):
        self.login("viewer")
        response = self.client.get(reverse("sales:product_list"))
        self.assertContains(response, "Widget")
        self.assertNotContains(response, "Retired Gadget")
        self.assertEqual(self.client.get(reverse("sales:product_create")).status_code, 403)

    def test_editor_sees_inactive_products_too(self):
        self.login("editor")
        response = self.client.get(reverse("sales:product_list"))
        self.assertContains(response, "Retired Gadget")

    def test_editor_can_create_and_it_is_audited(self):
        self.login("editor")
        response = self.client.post(reverse("sales:product_create"), self.product_data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(sku="C-3").unit_price, Decimal("10.50"))
        self.assertTrue(AuditLog.objects.filter(model_name="Product", action="created").exists())

    def test_negative_price_is_rejected(self):
        self.login("editor")
        response = self.client.post(
            reverse("sales:product_create"), self.product_data(unit_price="-1")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Product.objects.filter(sku="C-3").exists())

    def test_duplicate_sku_is_rejected(self):
        self.login("editor")
        response = self.client.post(
            reverse("sales:product_create"), self.product_data(sku="A-1")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Product.objects.filter(sku="A-1").count(), 1)

    def test_money_is_stored_exactly(self):
        for i in range(3):
            Product.objects.create(sku=f"X{i}", name="x", unit_price=Decimal("0.10"))
        total = sum(p.unit_price for p in Product.objects.filter(name="x"))
        self.assertEqual(total, Decimal("0.30"))  # with floats this would be 0.30000000000000004

class LeadTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.ann = Lead.objects.create(first_name="Ann", last_name="Lee", company="Initech", owner=self.rep1)
        self.bob = Lead.objects.create(first_name="Bob", last_name="Ray", company="Hooli", owner=self.rep2)

    def lead_data(self, **overrides):
        data = {
            "first_name": "Cy", "last_name": "Poe", "company": "Umbrella", "email": "",
            "phone": "", "source": "website", "status": "new", "notes": "",
        }
        data.update(overrides)
        return data

    def test_rep_sees_only_own_leads(self):
        self.login("rep1")
        response = self.client.get(reverse("sales:lead_list"))
        self.assertContains(response, "Initech")
        self.assertNotContains(response, "Hooli")

    def test_rep_created_lead_is_theirs_even_if_owner_is_posted(self):
        self.login("rep1")
        self.client.post(reverse("sales:lead_create"), self.lead_data(owner=self.rep2.pk))
        self.assertEqual(Lead.objects.get(company="Umbrella").owner, self.rep1)

    def test_status_cannot_be_set_to_converted_by_hand(self):
        self.login("rep1")
        response = self.client.post(
            reverse("sales:lead_edit", args=[self.ann.pk]),
            self.lead_data(first_name="Ann", last_name="Lee", company="Initech", status="converted"),
        )
        self.assertEqual(response.status_code, 200)
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.status, "new")

    def test_rep_cannot_edit_someone_elses_lead(self):
        self.login("rep1")
        response = self.client.get(reverse("sales:lead_edit", args=[self.bob.pk]))
        self.assertEqual(response.status_code, 404)


class ConvertLeadTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.lead = Lead.objects.create(
            first_name="Ann", last_name="Lee", company="Initech",
            email="ann@initech.test", phone="555", owner=self.rep1,
        )
        self.url = reverse("sales:lead_convert", args=[self.lead.pk])

    def convert_data(self, **overrides):
        data = {
            "customer": "", "new_customer_name": "Initech Inc", "title": "Initech rollout",
            "expected_value": "5000", "expected_close_date": "2026-06-30",
        }
        data.update(overrides)
        return data

    def test_convert_with_a_new_customer_creates_everything(self):
        self.login("rep1")
        response = self.client.post(self.url, self.convert_data())
        self.assertRedirects(response, reverse("sales:opportunity_board"))
        customer = Customer.objects.get(name="Initech Inc")
        self.assertEqual(customer.owner, self.rep1)
        contact = customer.contacts.get()
        self.assertEqual((contact.full_name, contact.email, contact.is_primary), ("Ann Lee", "ann@initech.test", True))
        opportunity = Opportunity.objects.get()
        self.assertEqual(opportunity.source_lead, self.lead)
        self.assertEqual(opportunity.owner, self.rep1)
        self.assertEqual(opportunity.expected_value, Decimal("5000.00"))
        self.assertEqual(opportunity.stage, "qualification")
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, "converted")

    def test_a_lead_cannot_be_converted_twice(self):
        self.login("rep1")
        self.client.post(self.url, self.convert_data())
        again = self.client.post(self.url, self.convert_data(new_customer_name="Another Co"))
        self.assertEqual(again.status_code, 302)
        self.assertEqual(Opportunity.objects.count(), 1)
        self.assertFalse(Customer.objects.filter(name="Another Co").exists())

    def test_rep_cannot_convert_into_someone_elses_customer(self):
        self.login("rep1")
        response = self.client.post(
            self.url, self.convert_data(customer=self.globex.pk, new_customer_name="")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Opportunity.objects.exists())

    def test_conversion_is_all_or_nothing(self):
        with mock.patch.object(Opportunity.objects, "create", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                convert_lead(
                    self.lead, fallback_owner=self.rep1, customer=None,
                    new_customer_name="Ghost Co", title="x",
                    expected_value=Decimal("1"), expected_close_date=None,
                )
        self.assertFalse(Customer.objects.filter(name="Ghost Co").exists())
        self.assertFalse(Contact.objects.filter(first_name="Ann").exists())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, "new")


class PipelineBoardTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.mine = Opportunity.objects.create(
            title="Acme deal", customer=self.acme, owner=self.rep1, expected_value="1000"
        )
        self.mine2 = Opportunity.objects.create(
            title="Acme add-on", customer=self.acme, owner=self.rep1, expected_value="2500"
        )
        self.theirs = Opportunity.objects.create(
            title="Globex deal", customer=self.globex, owner=self.rep2, expected_value="9000"
        )

    def move(self, opportunity, to, seen=None, **extra):
        return self.client.post(
            reverse("sales:opportunity_move", args=[opportunity.pk]),
            {"to": to, "from": seen or opportunity.stage},
            **extra,
        )

    def test_rep_sees_only_own_cards(self):
        self.login("rep1")
        response = self.client.get(reverse("sales:opportunity_board"))
        self.assertContains(response, "Acme deal")
        self.assertNotContains(response, "Globex deal")

    def test_move_to_the_next_stage_and_it_is_audited(self):
        self.login("rep1")
        response = self.move(self.mine, "proposal")
        self.assertEqual(response.status_code, 302)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.stage, "proposal")
        log = AuditLog.objects.filter(model_name="Opportunity", action="updated").first()
        self.assertEqual(log.changes["stage"], ["qualification", "proposal"])
        self.assertEqual(log.user, self.rep1)

    def test_cannot_skip_straight_to_won(self):
        self.login("rep1")
        self.move(self.mine, "won")
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.stage, "qualification")

    def test_stale_move_is_refused_when_someone_else_moved_it_first(self):
        # Rep looked at the board while the card was in Qualification...
        # ...but a colleague already moved it to Proposal.
        Opportunity.objects.filter(pk=self.mine.pk).update(stage="proposal")
        self.login("rep1")
        response = self.move(self.mine, "negotiation", seen="qualification", HTTP_HX_REQUEST="true")
        self.assertContains(response, "already moved")
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.stage, "proposal")

    def test_htmx_move_returns_only_the_board_fragment(self):
        self.login("rep1")
        response = self.move(self.mine, "proposal", HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="board"')
        self.assertNotContains(response, "<html")

    def test_rep_cannot_move_someone_elses_card(self):
        self.login("rep1")
        self.assertEqual(self.move(self.theirs, "proposal").status_code, 404)

    def test_viewer_sees_no_move_buttons_and_cannot_move(self):
        viewer = self.make_user("viewer", ["view_opportunity", "view_all_opportunity"])
        self.login("viewer")
        response = self.client.get(reverse("sales:opportunity_board"))
        self.assertContains(response, "Acme deal")
        self.assertNotContains(response, "Proposal →")
        self.assertEqual(self.move(self.mine, "proposal").status_code, 403)