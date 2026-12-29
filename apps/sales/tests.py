from datetime import date, timedelta
from io import StringIO
from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from decimal import Decimal
from unittest import mock
from apps.core.models import AuditLog, CompanyProfile, Notification
from apps.marketing.models import Campaign
from apps.stock.levels import level_of
from apps.stock.models import StockMovement
from apps.stock.services import start_counting

from .models import Delivery, DeliveryLine, Invoice, Payment, Contact, Customer, Product, Lead, Opportunity, Order, Quote, QuoteLine
from .services import (
    OrderRefused, PaymentRefused, cancel_order, convert_lead, create_invoice, create_order, deliver, record_payment,
    reverse_payment, undo_delivery, void_invoice,
)

REP_KEYS = [
    "view_customer", "add_customer", "change_customer",
    "view_contact", "add_contact", "change_contact",
    "view_lead", "add_lead", "change_lead",
    "view_opportunity", "add_opportunity", "change_opportunity",
    "view_quote", "add_quote", "change_quote",
]
MANAGER_KEYS = REP_KEYS + ["view_all_customer", "view_all_lead", "view_all_opportunity", "view_all_quote"]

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
        self.assertContains(response, "1 prospect (yours)")


class DashboardPipelineTests(SalesTestCase):
    """The Sales card shows the open pipeline by stage, under the same row rules."""

    def setUp(self):
        super().setUp()
        access = Permission.objects.get(content_type__app_label="core", codename="access_sales")
        for user in (self.rep1, self.boss):
            user.user_permissions.add(access)
        Opportunity.objects.create(title="A", customer=self.acme, owner=self.rep1,
                                   stage="proposal", expected_value=1000)
        Opportunity.objects.create(title="B", customer=self.globex, owner=self.rep2,
                                   stage="proposal", expected_value=3000)
        Opportunity.objects.create(title="C", customer=self.globex, owner=self.rep2,
                                   stage="won", expected_value=9999)
        Quote.objects.create(customer=self.acme, owner=self.rep1, status="sent")
        Quote.objects.create(customer=self.globex, owner=self.rep2, status="sent")
        Quote.objects.create(customer=self.acme, owner=self.rep1, status="draft")

    def stages(self, username):
        self.login(username)
        return {s["label"]: s for s in self.client.get(reverse("core:dashboard")).context["sales_stats"]["stages"]}

    def test_rep_sees_only_their_own_value_per_stage(self):
        proposal = self.stages("rep1")["Proposal"]
        self.assertEqual((proposal["count"], proposal["value"]), (1, 1000))

    def test_manager_sees_everyones_value_per_stage(self):
        proposal = self.stages("boss")["Proposal"]
        self.assertEqual((proposal["count"], proposal["value"]), (2, 4000))

    def test_won_deals_are_not_in_the_open_pipeline(self):
        self.assertEqual(set(self.stages("boss")), {"Qualification", "Proposal", "Negotiation"})
        # The won deal (9999) must not leak into the open-pipeline total either.
        stats = self.client.get(reverse("core:dashboard")).context["sales_stats"]
        self.assertEqual(stats["pipeline"], 4000)
        self.assertEqual(stats["open_deals"], 2)

    def test_bars_are_relative_to_the_biggest_stage(self):
        stages = self.stages("boss")
        self.assertEqual(stages["Proposal"]["pct"], 100)
        self.assertEqual(stages["Qualification"]["pct"], 0)

    def test_quotes_waiting_counts_only_sent_and_respects_ownership(self):
        self.login("rep1")
        self.assertEqual(self.client.get(reverse("core:dashboard")).context["sales_stats"]["quotes_waiting"], 1)
        self.login("boss")
        self.assertEqual(self.client.get(reverse("core:dashboard")).context["sales_stats"]["quotes_waiting"], 2)

    def test_user_who_sees_deals_but_not_customers_does_not_crash(self):
        user = self.make_user("dealonly", ["view_opportunity"])
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_sales"))
        self.login("dealonly")
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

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
    
    def test_lead_can_be_linked_to_a_campaign_but_not_to_a_finished_one(self):
        from datetime import date

        live = Campaign.objects.create(name="Live push", start_date=date(2026, 3, 1))
        done = Campaign.objects.create(name="Finished", start_date=date(2025, 1, 1), status="completed")
        self.login("rep1")
        page = self.client.get(reverse("sales:lead_create"))
        self.assertContains(page, "Live push")
        self.assertNotContains(page, "Finished")
        self.client.post(reverse("sales:lead_create"), self.lead_data(campaign=live.pk))
        self.assertEqual(Lead.objects.get(company="Umbrella").campaign, live)
        rejected = self.client.post(reverse("sales:lead_create"), self.lead_data(company="Nope", campaign=done.pk))
        self.assertEqual(rejected.status_code, 200)
        self.assertFalse(Lead.objects.filter(company="Nope").exists())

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

class QuoteTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.widget = Product.objects.create(sku="W-1", name="Widget", unit_price="19.99")

    def create_data(self, **overrides):
        """What the browser posts: the quote header plus 3 line rows (the 3rd one left empty)."""
        data = {
            "customer": self.acme.pk, "opportunity": "", "issue_date": "2026-12-01",
            "valid_until": "", "tax_rate": "11", "notes": "",
            "lines-TOTAL_FORMS": "3", "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000",
            "lines-0-product": self.widget.pk, "lines-0-description": "",
            "lines-0-quantity": "3", "lines-0-unit_price": "",
            "lines-1-product": "", "lines-1-description": "Setup fee",
            "lines-1-quantity": "1.5", "lines-1-unit_price": "10.01",
            "lines-2-product": "", "lines-2-description": "",
            "lines-2-quantity": "1", "lines-2-unit_price": "",
        }
        data.update(overrides)
        return data

    def make_quote(self, owner=None, status="draft"):
        quote = Quote.objects.create(
            customer=self.acme, owner=owner or self.rep1, tax_rate=Decimal("11"), status=status
        )
        QuoteLine.objects.create(quote=quote, description="Widget", quantity=3, unit_price="19.99")
        QuoteLine.objects.create(quote=quote, description="Setup fee", quantity="1.5", unit_price="10.01")
        return quote

    def change_status(self, quote, to, seen=None):
        return self.client.post(
            reverse("sales:quote_status", args=[quote.pk]),
            {"to": to, "from": seen or quote.status},
        )

    def test_create_with_lines_fills_in_product_and_calculates_totals(self):
        self.login("rep1")
        response = self.client.post(reverse("sales:quote_create"), self.create_data())
        quote = Quote.objects.get()
        self.assertRedirects(response, reverse("sales:quote_detail", args=[quote.pk]))
        self.assertRegex(quote.number, r"^Q-\d{4}-0001$")
        self.assertEqual(quote.owner, self.rep1)
        self.assertEqual(quote.lines.count(), 2)  # the empty third row was ignored
        widget_line = quote.lines.get(product=self.widget)
        self.assertEqual((widget_line.description, widget_line.unit_price), ("Widget", Decimal("19.99")))
        self.assertEqual(quote.subtotal, Decimal("74.99"))  # 3 x 19.99 + 1.5 x 10.01
        self.assertEqual(quote.tax_amount, Decimal("8.25"))
        self.assertEqual(quote.total, Decimal("83.24"))

    def test_line_price_is_a_snapshot_of_the_product_price(self):
        self.login("rep1")
        self.client.post(reverse("sales:quote_create"), self.create_data())
        self.widget.unit_price = Decimal("99.00")
        self.widget.save()
        self.assertEqual(Quote.objects.get().subtotal, Decimal("74.99"))

    def test_a_line_needs_a_product_or_a_description(self):
        self.login("rep1")
        data = self.create_data(**{"lines-1-description": ""})  # no product, no description
        response = self.client.post(reverse("sales:quote_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Quote.objects.exists())

    def test_opportunity_must_belong_to_the_customer(self):
        deal = Opportunity.objects.create(title="Globex deal", customer=self.globex, owner=self.rep1)
        self.login("rep1")
        response = self.client.post(
            reverse("sales:quote_create"), self.create_data(opportunity=deal.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Quote.objects.exists())

    def test_rep_cannot_quote_someone_elses_customer(self):
        self.login("rep1")
        response = self.client.post(
            reverse("sales:quote_create"), self.create_data(customer=self.globex.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Quote.objects.exists())

    def test_rep_sees_only_own_quotes(self):
        mine = self.make_quote(owner=self.rep1)
        theirs = self.make_quote(owner=self.rep2)
        self.login("rep1")
        listing = self.client.get(reverse("sales:quote_list"))
        self.assertContains(listing, mine.number)
        self.assertNotContains(listing, theirs.number)
        self.assertEqual(
            self.client.get(reverse("sales:quote_detail", args=[theirs.pk])).status_code, 404
        )

    def test_numbers_count_up(self):
        first, second = self.make_quote(), self.make_quote()
        self.assertTrue(first.number.endswith("-0001"))
        self.assertTrue(second.number.endswith("-0002"))

    def test_number_collision_is_retried(self):
        existing = self.make_quote()
        real_next_number = Quote._next_number
        calls = []

        def flaky(self):
            calls.append(1)
            return existing.number if len(calls) == 1 else real_next_number(self)

        with mock.patch.object(Quote, "_next_number", flaky):
            quote = Quote.objects.create(customer=self.acme)
        self.assertEqual(len(calls), 2)
        self.assertTrue(quote.number.endswith("-0002"))

    def test_detail_page_shows_the_totals(self):
        quote = self.make_quote()
        self.login("rep1")
        response = self.client.get(reverse("sales:quote_detail", args=[quote.pk]))
        self.assertContains(response, "83.24")
        self.assertContains(response, "Setup fee")

    def test_status_flow_and_sending_needs_a_line(self):
        empty = Quote.objects.create(customer=self.acme, owner=self.rep1)
        full = self.make_quote()
        self.login("rep1")
        self.change_status(empty, "sent")
        empty.refresh_from_db()
        self.assertEqual(empty.status, "draft")  # refused: no lines
        self.change_status(full, "sent")
        full.refresh_from_db()  # the page reloads between clicks
        self.change_status(full, "accepted")
        full.refresh_from_db()
        self.assertEqual(full.status, "accepted")
        self.change_status(full, "draft")  # accepted quotes are final
        full.refresh_from_db()
        self.assertEqual(full.status, "accepted")

    def test_stale_status_change_is_refused(self):
        quote = self.make_quote()
        Quote.objects.filter(pk=quote.pk).update(status="sent")  # a colleague sent it first
        self.login("rep1")
        self.change_status(quote, "accepted", seen="draft")
        quote.refresh_from_db()
        self.assertEqual(quote.status, "sent")

    def test_only_drafts_can_be_edited(self):
        quote = self.make_quote(status="sent")
        self.login("rep1")
        url = reverse("sales:quote_edit", args=[quote.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        response = self.client.post(url, self.create_data(tax_rate="50"))
        self.assertEqual(response.status_code, 302)
        quote.refresh_from_db()
        self.assertEqual(quote.tax_rate, Decimal("11.00"))

    def test_editing_a_draft_changes_lines_and_removes_marked_ones(self):
        quote = self.make_quote()
        first, second = quote.lines.all()
        self.login("rep1")
        data = {
            "customer": self.acme.pk, "opportunity": "", "issue_date": "2026-12-01",
            "valid_until": "", "tax_rate": "0", "notes": "",
            "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "2",
            "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000",
            "lines-0-id": first.pk, "lines-0-quote": quote.pk, "lines-0-product": "",
            "lines-0-description": "Widget", "lines-0-quantity": "10", "lines-0-unit_price": "19.99",
            "lines-1-id": second.pk, "lines-1-quote": quote.pk, "lines-1-product": "",
            "lines-1-description": "Setup fee", "lines-1-quantity": "1.5", "lines-1-unit_price": "10.01",
            "lines-1-DELETE": "on",
        }
        response = self.client.post(reverse("sales:quote_edit", args=[quote.pk]), data)
        self.assertEqual(response.status_code, 302)
        quote.refresh_from_db()
        self.assertEqual(quote.lines.count(), 1)
        self.assertEqual(quote.subtotal, Decimal("199.90"))
        self.assertEqual(quote.total, Decimal("199.90"))  # tax is now 0

    def test_quote_changes_are_audited(self):
        self.login("rep1")
        self.client.post(reverse("sales:quote_create"), self.create_data())
        self.assertTrue(AuditLog.objects.filter(model_name="Quote", action="created").exists())
        self.assertTrue(AuditLog.objects.filter(model_name="QuoteLine", action="created").exists())

class AcceptQuoteWinsDealTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.deal = Opportunity.objects.create(
            title="Acme deal", customer=self.acme, owner=self.rep1, stage="negotiation"
        )
        self.quote = Quote.objects.create(
            customer=self.acme, owner=self.rep1, opportunity=self.deal, status="sent"
        )
        QuoteLine.objects.create(quote=self.quote, description="Widget", quantity=1, unit_price="10")

    def respond(self, to):
        return self.client.post(
            reverse("sales:quote_status", args=[self.quote.pk]), {"to": to, "from": "sent"}
        )

    def test_accepting_a_quote_moves_its_deal_to_won(self):
        self.login("rep1")
        response = self.respond("accepted")
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.stage, "won")
        self.assertContains(self.client.get(response["Location"]), "moved to Won")
        log = AuditLog.objects.filter(model_name="Opportunity", action="updated").first()
        self.assertEqual(log.changes["stage"], ["negotiation", "won"])

    def test_a_deal_still_in_qualification_is_left_alone(self):
        Opportunity.objects.filter(pk=self.deal.pk).update(stage="qualification")
        self.login("rep1")
        self.respond("accepted")
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.stage, "qualification")
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "accepted")  # the quote itself is still accepted

    def test_rejecting_a_quote_leaves_the_deal_alone(self):
        self.login("rep1")
        self.respond("rejected")
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.stage, "negotiation")

    def test_someone_who_cannot_change_opportunities_cannot_win_a_deal_this_way(self):
        # Can see every deal (so the owner rule is not what stops them), but may not change deals.
        self.make_user(
            "quoter", ["view_quote", "change_quote", "view_all_quote", "view_all_opportunity"]
        )
        self.login("quoter")
        self.respond("accepted")
        self.quote.refresh_from_db()
        self.deal.refresh_from_db()
        self.assertEqual(self.quote.status, "accepted")
        self.assertEqual(self.deal.stage, "negotiation")

class InvoiceModelTests(SalesTestCase):
    def make(self, **extra):
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status="accepted")
        return Invoice.objects.create(customer=self.acme, quote=quote, total=Decimal("100.00"), **extra)

    def test_numbers_count_up_and_start_unpaid(self):
        first, second = self.make(), self.make()
        self.assertRegex(first.number, r"^INV-\d{4}-0001$")
        self.assertTrue(second.number.endswith("-0002"))
        self.assertEqual(first.status, Invoice.Status.UNPAID)

    def test_saving_again_keeps_the_number(self):
        invoice = self.make()
        number = invoice.number
        invoice.status = Invoice.Status.PAID
        invoice.save()
        self.assertEqual(invoice.number, number)

    def test_one_quote_can_only_be_invoiced_once(self):
        invoice = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Invoice.objects.create(customer=self.acme, quote=invoice.quote, total=1)

    def test_creating_an_invoice_is_audited(self):
        self.make()
        self.assertTrue(AuditLog.objects.filter(model_name="Invoice", action="created").exists())


class PaymentRuleTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status="accepted")
        self.invoice = Invoice.objects.create(customer=self.acme, quote=quote, total=Decimal("100.00"))

    def pay(self, amount, **extra):
        return record_payment(self.invoice, amount=Decimal(amount), recorded_by=self.boss, **extra)

    def status(self):
        self.invoice.refresh_from_db()
        return self.invoice.status

    def test_part_payment_then_the_rest(self):
        self.pay("40.00")
        self.assertEqual((self.status(), self.invoice.balance), ("partly_paid", Decimal("60.00")))
        self.pay("60.00")
        self.assertEqual((self.status(), self.invoice.balance), ("paid", Decimal("0.00")))

    def test_cannot_pay_more_than_is_owed(self):
        self.pay("90.00")
        with self.assertRaises(PaymentRefused):
            self.pay("10.01")
        self.assertEqual(Payment.objects.count(), 1)

    def test_zero_and_negative_are_refused(self):
        for amount in ("0.00", "-5.00"):
            with self.assertRaises(PaymentRefused):
                self.pay(amount)
        self.assertEqual(Payment.objects.count(), 0)

    def test_void_invoice_takes_no_money(self):
        self.invoice.status = "void"
        self.invoice.save()
        with self.assertRaises(PaymentRefused):
            self.pay("10.00")

    def test_payment_reads_well_and_is_audited(self):
        payment = self.pay("40.00")
        self.assertEqual(str(payment), f"40.00 for {self.invoice.number}")
        self.assertTrue(AuditLog.objects.filter(model_name="Payment", action="created").exists())


class InvoiceScreenTests(SalesTestCase):
    KEYS = ["view_invoice", "add_invoice", "view_payment"]

    def setUp(self):
        super().setUp()
        for user in (self.rep1, self.rep2, self.boss):
            for key in self.KEYS:
                user.user_permissions.add(Permission.objects.get(content_type__app_label="sales", codename=key))
        self.boss.user_permissions.add(
            Permission.objects.get(content_type__app_label="sales", codename="view_all_invoice"))

    def quote(self, status="accepted", price="50.00", owner=None):
        quote = Quote.objects.create(customer=self.acme, owner=owner or self.rep1, status=status, tax_rate=10)
        QuoteLine.objects.create(quote=quote, description="Widget", quantity=2, unit_price=Decimal(price))
        return quote

    def create(self, quote):
        return self.client.post(reverse("sales:invoice_create", args=[quote.pk]))

    def test_accepted_quote_becomes_an_invoice_with_copied_total(self):
        quote = self.quote()
        self.login("rep1")
        response = self.create(quote)
        invoice = Invoice.objects.get()
        self.assertRedirects(response, reverse("sales:invoice_detail", args=[invoice.pk]))
        self.assertEqual((invoice.total, invoice.owner, invoice.customer), (Decimal("110.00"), self.rep1, self.acme))
        self.assertEqual((invoice.due_date - invoice.issue_date).days, 30)
        # Changing the quote's line later must not change what was billed.
        quote.lines.update(unit_price=Decimal("999"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.total, Decimal("110.00"))

    def test_only_accepted_quotes_with_money_can_be_invoiced_and_only_once(self):
        self.login("rep1")
        self.create(self.quote(status="draft"))
        self.create(self.quote(status="sent"))
        self.create(self.quote(price="0"))
        self.assertEqual(Invoice.objects.count(), 0)
        good = self.quote()
        self.create(good)
        self.create(good)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_a_voided_invoice_frees_its_quote(self):
        quote = self.quote()
        self.login("rep1")
        self.create(quote)
        old = Invoice.objects.get()
        void_invoice(old)
        page = self.client.get(reverse("sales:quote_detail", args=[quote.pk]))
        self.assertContains(page, "Create invoice")
        self.assertContains(page, f"{old.number} (void)")
        self.create(quote)
        self.create(quote)  # one live invoice at a time
        self.assertEqual(sorted(Invoice.objects.values_list("status", flat=True)), ["unpaid", "void"])

    def test_invoice_shows_its_own_lines_and_tax(self):
        quote = self.quote()
        self.login("rep1")
        self.create(quote)
        quote.lines.update(description="Changed", unit_price=Decimal("999"))
        Quote.objects.update(tax_rate=50)
        invoice = Invoice.objects.get()
        self.assertEqual((invoice.subtotal, invoice.tax_rate, invoice.tax_amount), (Decimal("100.00"), Decimal("10.00"), Decimal("10.00")))
        page = self.client.get(reverse("sales:invoice_detail", args=[invoice.pk]))
        self.assertContains(page, "Widget")
        self.assertContains(page, "Tax (10%)")
        self.assertNotContains(page, "Changed")

    def test_updating_copies_lines_and_tax_to_existing_invoices(self):
        import importlib
        from django.apps import apps

        quote = self.quote()
        old = Invoice.objects.create(customer=self.acme, quote=quote, total=quote.total)  # as made before this version
        importlib.import_module("apps.sales.migrations.0011_copy_lines_to_invoices").copy_lines(apps, None)
        old.refresh_from_db()
        self.assertEqual([(l.description, l.quantity, l.unit_price) for l in old.lines.all()], [("Widget", 2, 50)])
        self.assertEqual((old.tax_rate, old.tax_amount), (10, Decimal("10.00")))

    def test_smallest_quantity_is_allowed(self):
        QuoteLine(quote=self.quote(), description="Pinch", quantity=Decimal("0.01"), unit_price=1).full_clean()

    def test_creating_needs_post_the_key_and_your_own_quote(self):
        quote = self.quote()
        self.login("rep1")
        self.assertEqual(self.client.get(reverse("sales:invoice_create", args=[quote.pk])).status_code, 405)
        self.login("rep2")
        self.assertEqual(self.create(quote).status_code, 404)
        self.make_user("looker", ["view_quote", "view_all_quote"])
        self.login("looker")
        self.assertEqual(self.create(quote).status_code, 403)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_rep_sees_only_their_invoices_and_manager_sees_all(self):
        self.login("rep1")
        self.create(self.quote())
        invoice = Invoice.objects.get()
        self.assertContains(self.client.get(reverse("sales:invoice_list")), invoice.number)
        self.assertContains(self.client.get(reverse("sales:invoice_detail", args=[invoice.pk])), "Still owed")
        self.login("rep2")
        self.assertNotContains(self.client.get(reverse("sales:invoice_list")), invoice.number)
        self.assertEqual(self.client.get(reverse("sales:invoice_detail", args=[invoice.pk])).status_code, 404)
        self.login("boss")
        self.assertContains(self.client.get(reverse("sales:invoice_list")), invoice.number)

    def test_quote_page_offers_create_then_links_to_the_invoice(self):
        quote = self.quote()
        url = reverse("sales:quote_detail", args=[quote.pk])
        self.login("rep1")
        self.assertContains(self.client.get(url), "Create invoice")
        self.create(quote)
        page = self.client.get(url)
        self.assertNotContains(page, "Create invoice")
        self.assertContains(page, Invoice.objects.get().number)

    def test_list_filters_by_status_and_search(self):
        self.login("rep1")
        self.create(self.quote())
        url = reverse("sales:invoice_list")
        self.assertEqual(len(self.client.get(url, {"status": "paid"}).context["invoices"]), 0)
        self.assertEqual(len(self.client.get(url, {"status": "unpaid", "q": "acme"}).context["invoices"]), 1)
        self.assertEqual(len(self.client.get(url, {"q": "nobody"}).context["invoices"]), 0)


class InvoiceRoleTests(TestCase):
    """Who gets which billing keys, as seeded."""

    def test_seeded_roles(self):
        call_command("seed_roles", stdout=StringIO())
        def has(role, key):
            return Group.objects.get(name=role).permissions.filter(codename=key).exists()
        self.assertTrue(has("Finance", "add_payment"))
        self.assertTrue(has("Sales Rep", "add_invoice"))
        self.assertFalse(has("Sales Rep", "view_all_invoice"))
        self.assertFalse(has("Sales Rep", "add_payment"))
        self.assertFalse(has("Sales Manager", "add_payment"))
        self.assertFalse(has("Company Admin", "add_invoice"))
        self.assertFalse(Group.objects.filter(permissions__codename="delete_invoice").exists())


class PaymentScreenTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.cashier = self.make_user("cashier", ["view_invoice", "view_all_invoice", "add_payment", "change_invoice"])
        self.make_user("looker", ["view_invoice", "view_all_invoice"])
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status="accepted")
        self.invoice = Invoice.objects.create(customer=self.acme, quote=quote, owner=self.rep1,
                                              total=Decimal("100.00"))

    def url(self, name="invoice_detail"):
        return reverse(f"sales:{name}", args=[self.invoice.pk])

    def pay(self, amount, **extra):
        data = {"amount": amount, "paid_on": date.today().isoformat(), "method": "cash", "reference": ""}
        data.update(extra)
        return self.client.post(self.url("payment_add"), data)

    def status(self):
        self.invoice.refresh_from_db()
        return self.invoice.status

    def test_recording_a_payment(self):
        self.login("cashier")
        self.assertRedirects(self.pay("40", reference="TRX9"), self.url())
        payment = Payment.objects.get()
        self.assertEqual((payment.amount, payment.method, payment.reference, payment.recorded_by),
                         (Decimal("40.00"), "cash", "TRX9", self.cashier))
        self.assertEqual(self.status(), "partly_paid")
        self.assertContains(self.client.get(self.url()), "TRX9")

    def test_overpaying_and_future_dates_show_an_error_and_save_nothing(self):
        self.login("cashier")
        self.assertContains(self.pay("100.01"), "more than the 100.00 still owed")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.assertContains(self.pay("10", paid_on=tomorrow), "in the future")
        self.assertEqual(Payment.objects.count(), 0)

    def test_form_disappears_once_paid(self):
        self.login("cashier")
        self.assertContains(self.client.get(self.url()), "Record a payment")
        self.pay("100")
        self.assertEqual(self.status(), "paid")
        page = self.client.get(self.url())
        self.assertNotContains(page, "Record a payment")
        self.assertNotContains(page, ">Void<")

    def test_without_the_keys_there_is_no_form_and_no_way_in(self):
        self.login("looker")
        page = self.client.get(self.url())
        self.assertNotContains(page, "Record a payment")
        self.assertNotContains(page, ">Void<")
        self.assertEqual(self.pay("10").status_code, 403)
        self.assertEqual(self.client.post(self.url("invoice_void")).status_code, 403)
        self.assertEqual((Payment.objects.count(), self.status()), (0, "unpaid"))

    def test_payment_and_void_need_post(self):
        self.login("cashier")
        for name in ("payment_add", "invoice_void"):
            self.assertEqual(self.client.get(self.url(name)).status_code, 405)

    def test_cannot_touch_an_invoice_you_cannot_see(self):
        self.make_user("outsider", ["view_invoice", "add_payment", "change_invoice"])
        self.login("outsider")
        self.assertEqual(self.pay("10").status_code, 404)
        self.assertEqual(self.client.post(self.url("invoice_void")).status_code, 404)

    def test_void_an_unpaid_invoice(self):
        self.login("cashier")
        self.client.post(self.url("invoice_void"))
        self.assertEqual(self.status(), "void")
        page = self.client.get(self.url())
        self.assertContains(page, "VOID")
        self.assertNotContains(page, "Record a payment")
        self.pay("10")
        self.assertEqual(Payment.objects.count(), 0)

    def test_cannot_void_after_money_arrived(self):
        self.login("cashier")
        self.pay("10")
        self.client.post(self.url("invoice_void"))
        self.assertEqual(self.status(), "partly_paid")


class DashboardInvoiceTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        access = Permission.objects.get(content_type__app_label="core", codename="access_sales")
        for user in (self.rep1, self.boss):
            user.user_permissions.add(access, Permission.objects.get(codename="view_invoice"))
        self.boss.user_permissions.add(Permission.objects.get(codename="view_all_invoice"))
        late = date.today() - timedelta(days=1)
        soon = date.today() + timedelta(days=10)
        mine = self.invoice(self.rep1, "100.00", late)
        record_payment(mine, amount=Decimal("30.00"), recorded_by=self.boss)
        self.invoice(self.rep2, "200.00", soon)
        record_payment(self.invoice(self.rep1, "500.00", late), amount=Decimal("500.00"), recorded_by=self.boss)
        void = self.invoice(self.rep1, "900.00", late)
        void.status = "void"
        void.save()

    def invoice(self, owner, total, due):
        quote = Quote.objects.create(customer=self.acme, owner=owner, status="accepted")
        return Invoice.objects.create(customer=self.acme, quote=quote, owner=owner,
                                      total=Decimal(total), due_date=due)

    def stats(self, username):
        self.login(username)
        return self.client.get(reverse("core:dashboard")).context["sales_stats"]["invoices"]

    def test_totals_count_only_money_still_owed(self):
        self.assertEqual(self.stats("boss"), {
            "unpaid_count": 2, "unpaid": Decimal("270.00"),
            "overdue_count": 1, "overdue": Decimal("70.00"),
        })

    def test_rep_sees_only_their_own(self):
        stats = self.stats("rep1")
        self.assertEqual((stats["unpaid_count"], stats["unpaid"]), (1, Decimal("70.00")))
        self.assertEqual([(line["count"], line["text"]) for line in self.client.get(reverse("core:dashboard")).context["todo"]], [(1, "overdue invoice")])


class PaymentReversalTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.cashier = self.make_user("cashier", ["view_invoice", "view_all_invoice", "add_payment", "change_invoice"])
        self.make_user("looker", ["view_invoice", "view_all_invoice"])
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status="accepted")
        self.invoice = Invoice.objects.create(customer=self.acme, quote=quote, total=Decimal("100.00"))
        self.first = record_payment(self.invoice, amount=Decimal("40.00"), recorded_by=self.cashier)
        self.second = record_payment(self.invoice, amount=Decimal("60.00"), recorded_by=self.cashier)

    def post(self, payment, reason="Typed twice"):
        return self.client.post(reverse("sales:payment_reverse", args=[payment.pk]), {"reason": reason})

    def state(self):
        self.invoice.refresh_from_db()
        return self.invoice.status, self.invoice.amount_paid

    def test_reversing_keeps_both_entries_and_fixes_the_status(self):
        self.login("cashier")
        self.post(self.second)
        self.assertEqual(self.state(), ("partly_paid", Decimal("40.00")))
        entry = Payment.objects.get(reverses=self.second)
        self.assertEqual((entry.amount, entry.reason, entry.recorded_by), (Decimal("-60.00"), "Typed twice", self.cashier))
        self.post(self.first)
        self.assertEqual(self.state(), ("unpaid", Decimal("0.00")))
        self.assertEqual(Payment.objects.count(), 4)

    def test_no_double_reversal_no_reversing_a_reversal_and_reason_needed(self):
        with self.assertRaises(PaymentRefused):
            reverse_payment(self.first, recorded_by=self.cashier, reason="   ")
        entry = reverse_payment(self.first, recorded_by=self.cashier, reason="oops")
        for payment in (self.first, entry):
            with self.assertRaises(PaymentRefused):
                reverse_payment(payment, recorded_by=self.cashier, reason="again")
        self.assertEqual(Payment.objects.count(), 3)

    def test_after_reversing_everything_it_can_be_voided(self):
        self.login("cashier")
        url = reverse("sales:invoice_detail", args=[self.invoice.pk])
        self.assertNotContains(self.client.get(url), ">Void<")
        self.post(self.first)
        self.post(self.second)
        self.assertContains(self.client.get(url), ">Void<")
        self.client.post(reverse("sales:invoice_void", args=[self.invoice.pk]))
        self.assertEqual(self.state()[0], "void")

    def test_needs_the_key_post_and_sight_of_the_invoice(self):
        self.login("looker")
        self.assertNotContains(self.client.get(reverse("sales:invoice_detail", args=[self.invoice.pk])),
                               "Reverse this payment")
        self.assertEqual(self.post(self.first).status_code, 403)
        self.make_user("outsider", ["view_invoice", "add_payment"])
        self.login("outsider")
        self.assertEqual(self.post(self.first).status_code, 404)
        self.login("cashier")
        self.assertEqual(self.client.get(reverse("sales:payment_reverse", args=[self.first.pk])).status_code, 405)
        self.assertEqual(Payment.objects.count(), 2)


class CsvTests(SalesTestCase):
    def rows(self, response):
        from apps.core.tests import csv_rows
        return csv_rows(response)

    def test_customer_export_follows_the_row_rule_and_filters(self):
        Customer.objects.create(name="=HYPERLINK(evil)", owner=self.rep1, status="active")
        self.login("rep1")
        rows = self.rows(self.client.get(reverse("sales:customer_list"), {"export": "csv"}))
        self.assertEqual(rows[0][:2], ["name", "industry"])
        self.assertEqual(sorted(r[0] for r in rows[1:]), ["'=HYPERLINK(evil)", "Acme Corp"])  # no Globex: not theirs
        active = self.rows(self.client.get(reverse("sales:customer_list"), {"export": "csv", "status": "active"}))
        self.assertEqual([r[0] for r in active[1:]], ["'=HYPERLINK(evil)"])
        self.login("boss")
        self.assertEqual(len(self.rows(self.client.get(reverse("sales:customer_list"), {"export": "csv"}))), 4)

    def test_lead_export_only_your_own(self):
        Lead.objects.create(first_name="Mine", last_name="L", owner=self.rep1)
        Lead.objects.create(first_name="Theirs", last_name="L", owner=self.rep2)
        self.login("rep1")
        rows = self.rows(self.client.get(reverse("sales:lead_list"), {"export": "csv"}))
        self.assertEqual([r[0] for r in rows[1:]], ["Mine"])

    def test_imported_customers_belong_to_whoever_imports_them(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        url = reverse("core:csv_import", args=["customers"])
        self.login("boss")  # a manager could assign owners on the form, but an import never does
        text = "name,email,status,owner,website\nNewCo,a@b.com,Active customer,rep2,\nOldCo,,,,not a url"
        page = self.client.post(url, {"file": SimpleUploadedFile("c.csv", text.encode())})
        self.assertContains(page, "Enter a valid URL")
        fixed = text.replace("not a url", "https://old.example.com")
        self.assertContains(self.client.post(url, {"file": SimpleUploadedFile("c.csv", fixed.encode())}), "All 2 rows look fine")
        self.client.post(url, {"confirm": "1"})
        self.assertEqual(
            set(Customer.objects.filter(name__in=["NewCo", "OldCo"]).values_list("name", "owner__username", "status")),
            {("NewCo", "boss", "active"), ("OldCo", "boss", "prospect")},
        )

    def test_customer_import_needs_the_add_key(self):
        self.make_user("viewer", ["view_customer"])
        self.login("viewer")
        self.assertEqual(self.client.get(reverse("core:csv_import", args=["customers"])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("sales:customer_list")), "Import CSV")


class ConfirmDialogTests(SalesTestCase):
    """Steps that cannot be undone ask first; everyday steps do not."""

    def test_accepting_a_quote_asks_first(self):
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, tax_rate=Decimal("11"), status="sent")
        self.login("rep1")
        page = self.client.get(reverse("sales:quote_detail", args=[quote.pk]))
        self.assertContains(page, f'data-confirm="Mark {quote.number} as accepted?', count=1)  # not on reject or recall

    def test_marking_a_deal_lost_asks_first(self):
        Opportunity.objects.create(title="Acme deal", customer=self.acme, owner=self.rep1, expected_value="1000")
        self.login("rep1")
        page = self.client.get(reverse("sales:opportunity_board"))
        self.assertContains(page, 'hx-confirm="Mark Acme deal as lost?"', count=1)  # not on "Proposal"


class OrderTestCase(SalesTestCase):
    def setUp(self):
        super().setUp()
        for user in (self.rep1, self.rep2, self.boss):
            for key in ("view_order", "add_order", "change_order", "add_invoice", "view_invoice"):
                user.user_permissions.add(Permission.objects.get(content_type__app_label="sales", codename=key))
        self.boss.user_permissions.add(Permission.objects.get(codename="view_all_order"))

    def quote(self, status="accepted", lines=1):
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status=status, tax_rate=10)
        for _ in range(lines):
            QuoteLine.objects.create(quote=quote, description="Widget", quantity=2, unit_price=Decimal("50.00"))
        return quote

    def create(self, quote):
        return self.client.post(reverse("sales:order_create", args=[quote.pk]))

    def act(self, name, order, **data):
        return self.client.post(reverse(f"sales:{name}", args=[order.pk]), data, follow=True)


class OrderTests(OrderTestCase):
    """An accepted quote becomes an order; a wrong order is cancelled, never deleted."""

    def test_accepted_quote_becomes_an_order_with_its_own_lines(self):
        quote = self.quote(lines=2)
        self.login("rep1")
        response = self.create(quote)
        order = Order.objects.get()
        self.assertRedirects(response, reverse("sales:order_detail", args=[order.pk]))
        self.assertRegex(order.number, r"^SO-\d{4}-0001$")
        self.assertEqual((order.status, order.owner, order.lines.count()), ("open", self.rep1, 2))
        line = order.lines.first()
        self.assertEqual((line.description, line.quantity, line.unit_price), ("Widget", 2, 50))
        self.assertContains(self.client.get(reverse("sales:order_detail", args=[order.pk])), "220.00")
        self.assertTrue(AuditLog.objects.filter(model_name="Order", action="created").exists())

    def test_only_accepted_quotes_with_lines_and_only_once(self):
        self.login("rep1")
        for quote in (self.quote("draft"), self.quote("sent"), self.quote("rejected"), self.quote(lines=0)):
            self.create(quote)
        self.assertEqual(Order.objects.count(), 0)
        good = self.quote()
        self.create(good)
        self.create(good)
        self.assertEqual(Order.objects.count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.create(quote=good)

    def test_cancel_needs_a_reason_is_final_and_frees_the_quote(self):
        quote = self.quote()
        self.login("rep1")
        self.create(quote)
        order = Order.objects.get()
        self.assertContains(self.act("order_cancel", order, reason="  "), "Say why")
        self.assertContains(self.act("order_cancel", order, reason="Wrong customer"), "Wrong customer")
        order.refresh_from_db()
        self.assertEqual((order.status, order.cancelled_by, order.cancel_reason), ("cancelled", self.rep1, "Wrong customer"))
        self.assertIsNotNone(order.cancelled_at)
        self.assertContains(self.act("order_cancel", order, reason="Again"), "already cancelled")
        for day in ("2099-01-01", "not a date"):
            self.assertContains(self.act("order_date", order, expected_date=day), "be changed")
        order.refresh_from_db()
        self.assertEqual((order.cancel_reason, order.expected_date), ("Wrong customer", None))
        page = self.client.get(reverse("sales:quote_detail", args=[quote.pk]))
        self.assertContains(page, f"{order.number} (cancelled)")
        self.assertContains(page, "Create order")
        self.assertContains(page, "Create invoice")
        self.create(quote)
        self.assertEqual(sorted(Order.objects.values_list("status", flat=True)), ["cancelled", "open"])

    def test_numbers_go_on_past_9999(self):
        first = Order.objects.create(quote=self.quote())
        Order.objects.filter(pk=first.pk).update(number=first.number.replace("0001", "9999"))
        numbers = [Order.objects.create(quote=self.quote()).number[-6:] for _ in range(2)]
        self.assertEqual(numbers, ["-10000", "-10001"])

    def test_expected_date_is_saved_but_not_before_the_order(self):
        self.login("rep1")
        self.create(self.quote())
        order = Order.objects.get()
        self.assertContains(self.act("order_date", order, expected_date="2000-01-01"), "before the order date")
        self.act("order_date", order, expected_date="2099-01-01")
        order.refresh_from_db()
        self.assertEqual(order.expected_date, date(2099, 1, 1))

    def test_someone_elses_order_is_not_found_and_keys_are_needed(self):
        quote = self.quote()
        self.login("rep2")
        self.assertEqual(self.create(quote).status_code, 404)
        self.login("rep1")
        self.create(quote)
        order = Order.objects.get()
        detail = reverse("sales:order_detail", args=[order.pk])
        self.assertEqual(self.client.get(reverse("sales:order_cancel", args=[order.pk])).status_code, 405)
        self.login("rep2")
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.act("order_cancel", order, reason="x").status_code, 404)
        self.assertEqual(self.act("order_date", order, expected_date="2099-01-01").status_code, 404)
        self.assertNotContains(self.client.get(reverse("sales:order_list")), order.number)
        self.login("boss")
        self.assertContains(self.client.get(reverse("sales:order_list")), order.number)
        self.make_user("looker", ["view_order", "view_all_order", "view_quote", "view_all_quote"])
        self.login("looker")
        self.assertNotContains(self.client.get(detail), "Cancel this order")
        self.assertEqual(self.act("order_cancel", order, reason="x").status_code, 403)
        self.assertEqual(self.create(quote).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, "open")

    def test_list_filters_by_status_and_search(self):
        self.login("rep1")
        self.create(self.quote())
        url = reverse("sales:order_list")
        for query, found in (({"status": "open", "q": "acme"}, 1), ({"status": "cancelled"}, 0), ({"q": "nobody"}, 0)):
            self.assertEqual(len(self.client.get(url, query).context["orders"]), found, query)


class OrderAndInvoiceTests(OrderTestCase):
    """An order and an invoice of the same quote point at each other."""

    WARNING = "Cancelling the order does not cancel the invoice."

    def setUp(self):
        super().setUp()
        self.order, self.invoice = create_order(self.quote()), None
        self.page = reverse("sales:order_detail", args=[self.order.pk])
        self.login("rep1")

    def bill(self):
        self.invoice = create_invoice(self.order.quote)
        return self.invoice

    def test_cancelling_an_invoiced_order_warns_and_leaves_the_invoice(self):
        create_invoice(self.quote())  # another quote's invoice is no reason to warn
        self.assertNotContains(self.client.get(self.page), self.WARNING)
        invoice = self.bill()
        page = self.client.get(self.page)
        self.assertContains(page, self.WARNING)
        self.assertContains(page, f"Invoice {invoice.number} stays open")  # in the "are you sure?" question
        self.assertContains(page, reverse("sales:invoice_detail", args=[invoice.pk]))
        self.assertContains(self.act("order_cancel", self.order, reason="Stop"), f"Invoice {invoice.number} was not cancelled with it.")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "unpaid")

    def test_a_void_invoice_gives_no_warning(self):
        void_invoice(self.bill())
        self.assertNotContains(self.client.get(self.page), self.WARNING)
        self.assertNotContains(self.act("order_cancel", self.order, reason="Stop"), "was not cancelled with it")

    def test_each_side_shows_only_what_you_may_see(self):
        invoice = self.bill()
        bill = reverse("sales:invoice_detail", args=[invoice.pk])
        self.assertContains(self.client.get(bill), f"Order {self.order.number}")
        self.make_user("orders", ["view_order", "view_all_order", "view_all_invoice"])  # "see all" without "view" opens nothing
        self.login("orders")
        self.assertNotContains(self.client.get(self.page), invoice.number)
        self.make_user("bills", ["view_invoice", "view_all_invoice", "view_all_order"])
        self.login("bills")
        self.assertNotContains(self.client.get(bill), self.order.number)
        self.login("rep1")
        cancel_order(self.order, cancelled_by=self.rep1, reason="Stop")
        self.assertNotContains(self.client.get(bill), self.order.number)


class DeliveryTests(OrderTestCase):
    """Goods leave stock through the Stock module's own rules, and the order knows what is still to come."""

    def setUp(self):
        super().setUp()
        self.staff = self.make_user("staff", ["view_order", "view_all_order", "add_delivery"])
        self.manager = self.make_user("manager", ["view_order", "view_all_order", "add_delivery", "undo_delivery"])
        self.chair = Product.objects.create(sku="CH", name="Chair", unit="pcs", unit_price=50)
        self.stock = start_counting(self.chair, opening=8)
        quote = Quote.objects.create(customer=self.acme, owner=self.rep1, status="accepted")
        QuoteLine.objects.create(quote=quote, product=self.chair, description="Chair", quantity=10, unit_price=Decimal("77.77"))
        QuoteLine.objects.create(quote=quote, description="Assembly", quantity=1, unit_price=40)
        self.order = create_order(quote)
        self.chairs, self.assembly = self.order.lines.all()

    def deliver(self, chairs=0, assembly=0):
        return deliver(self.order, {self.chairs.pk: Decimal(chairs), self.assembly.pk: Decimal(assembly)}, delivered_by=self.staff)

    def state(self):
        return Order.objects.get(pk=self.order.pk).status, level_of(self.stock)

    def refused(self, text):
        return self.assertRaisesMessage(OrderRefused, text)

    def test_part_first_and_then_the_rest(self):
        note = self.deliver(chairs=3)
        self.assertRegex(note.number, r"^DN-\d{4}-0001$")
        self.assertEqual(self.state(), ("partly_delivered", 5))
        entry = StockMovement.objects.first()
        self.assertEqual((entry.kind, entry.quantity, entry.document, entry.reference), ("out", -3, self.order.number, note.number))
        message = Notification.objects.get()
        self.assertEqual((message.recipient, message.text), (self.rep1, f"{self.order.number} for Acme Corp is now partly delivered."))
        StockMovement.objects.create(item=self.stock, kind="in", quantity=5)
        self.deliver(chairs=7, assembly=1)
        self.assertEqual(self.state(), ("delivered", 3))
        self.assertIsNone(DeliveryLine.objects.get(line=self.assembly).movement)
        with self.refused("is delivered"):
            self.deliver(chairs=1)

    def test_never_more_than_ordered_or_in_stock_and_nothing_half_saved(self):
        for chairs, assembly, text in ((11, 0, "only 10 still to deliver"), (0, 0, "Fill in"), (-1, 0, "less than zero"), (9, 1, "Chair: There are only 8 pcs")):
            with self.subTest(chairs=chairs, assembly=assembly), self.refused(text):
                self.deliver(chairs=chairs, assembly=assembly)
        other = create_order(self.quote())
        with self.refused("not on this order"):
            deliver(other, {self.chairs.pk: Decimal(1)}, delivered_by=self.staff)
        self.assertEqual((Delivery.objects.count(), self.state()), (0, ("open", 8)))
        with self.assertRaises(IntegrityError), transaction.atomic():
            DeliveryLine.objects.create(delivery=Delivery.objects.create(order=other), line=self.chairs, quantity=0)

    def test_without_the_stock_module_only_the_order_changes(self):
        company = CompanyProfile.load()
        company.modules_off = ["stock", "purchasing"]
        company.save()
        self.deliver(chairs=10, assembly=1)  # more than the 8 that were once counted
        self.assertEqual(self.state(), ("delivered", 8))

    def test_undo_puts_the_goods_back(self):
        note = self.deliver(chairs=8, assembly=1)
        with self.refused("Say why the delivery"):
            undo_delivery(note, undone_by=self.manager, reason=" ")
        undo_delivery(note, undone_by=self.manager, reason="Truck broke down")
        self.assertEqual(self.state(), ("open", 8))
        with self.refused("already been undone"):
            undo_delivery(note, undone_by=self.manager, reason="x")
        self.deliver(chairs=8)
        self.assertEqual(self.state(), ("partly_delivered", 0))

    def test_stopping_a_partly_delivered_order_closes_it(self):
        note = self.deliver(chairs=3)
        order = cancel_order(self.order, cancelled_by=self.rep1, reason="Customer has enough")
        self.assertEqual((order.status, level_of(self.stock)), ("closed", 5))
        with self.refused("is closed"):
            self.deliver(chairs=1)
        with self.refused("is closed"):
            undo_delivery(note, undone_by=self.manager, reason="x")
        with self.refused("already has an order"):  # a part was delivered, so the quote is used up
            create_order(self.order.quote)

    def test_warehouse_delivers_without_seeing_prices(self):
        self.login("staff")
        url = reverse("sales:order_detail", args=[self.order.pk])
        page = self.client.get(url)
        self.assertContains(page, "8 in stock")
        for text in ("77.77", "Subtotal", "Cancel this order", "Expected delivery:"):
            self.assertNotContains(page, text)
        boxes = {f"line_{self.chairs.pk}": "9", f"line_{self.assembly.pk}": ""}
        self.assertContains(self.act("order_deliver", self.order, **boxes), "There are only 8 pcs in stock.")
        self.assertContains(self.act("order_deliver", self.order, **{**boxes, f"line_{self.chairs.pk}": "2"}), "ready to print")
        note = Delivery.objects.get()
        paper = self.client.get(reverse("sales:delivery_detail", args=[note.pk]))
        self.assertContains(paper, "2 pcs")
        self.assertNotContains(paper, "77.77")
        self.assertEqual(self.act("delivery_undo", note, reason="x").status_code, 403)
        self.login("manager")
        self.assertContains(self.act("delivery_undo", note, reason="Wrong truck"), "Why: Wrong truck")
        for name, record in (("order_deliver", self.order), ("delivery_undo", note)):
            self.assertEqual(self.client.get(reverse(f"sales:{name}", args=[record.pk])).status_code, 405, name)

    def test_reps_follow_their_own_deliveries_only(self):
        note = self.deliver(chairs=2)
        paper = reverse("sales:delivery_detail", args=[note.pk])
        self.login("rep1")
        self.assertContains(self.client.get(reverse("sales:order_detail", args=[self.order.pk])), note.number)
        self.assertEqual(self.client.get(paper).status_code, 200)
        self.assertEqual(self.act("order_deliver", self.order).status_code, 403)
        self.login("rep2")
        self.assertEqual(self.client.get(paper).status_code, 404)
        self.rep2.user_permissions.add(*Permission.objects.filter(codename__in=["add_delivery", "undo_delivery"]))
        self.assertEqual(self.act("order_deliver", self.order).status_code, 404)
        self.assertEqual(self.act("delivery_undo", note, reason="x").status_code, 404)

    def test_to_deliver_and_late(self):
        done, late = create_order(self.quote()), create_order(self.quote())
        deliver(done, {done.lines.get().pk: Decimal(2)}, delivered_by=self.staff)
        Order.objects.update(expected_date=date(2020, 1, 1))
        Order.objects.filter(pk=self.order.pk).update(expected_date=None)
        self.login("staff")
        for status, found in (("to_deliver", {self.order, late}), ("late", {late}), ("delivered", {done})):
            self.assertEqual(set(self.client.get(reverse("sales:order_list"), {"status": status}).context["orders"]), found, status)

    def test_seeded_roles(self):
        call_command("seed_roles", stdout=StringIO())
        def roles(key):
            return set(Group.objects.filter(permissions__codename=key).values_list("name", flat=True))
        self.assertEqual(roles("add_delivery"), {"Super Admin", "Sales Manager", "Stock Manager", "Stock Staff"})
        self.assertEqual(roles("undo_delivery"), {"Super Admin", "Stock Manager"})
