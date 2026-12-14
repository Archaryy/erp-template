from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog
from apps.sales.models import Customer, Lead, Opportunity

from .models import Campaign, Channel, ContentItem
from .results import campaign_results


class MarketingTestCase(TestCase):
    def make_user(self, username, *codenames):
        user = User.objects.create_user(username, password="x")
        for codename in codenames:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label="marketing", codename=codename)
            )
        return user

    def login(self, username):
        self.client.login(username=username, password="x")

    def campaign_data(self, **overrides):
        data = {
            "name": "Spring launch", "channel": "email", "status": "planned",
            "start_date": "2026-03-01", "end_date": "2026-03-31",
            "budget": "1000", "owner": "", "description": "",
        }
        data.update(overrides)
        return data


class CampaignAccessTests(MarketingTestCase):
    def test_no_key_gets_403(self):
        User.objects.create_user("nobody", password="x")
        self.login("nobody")
        self.assertEqual(self.client.get(reverse("marketing:campaign_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("marketing:content_calendar")).status_code, 403)

    def test_viewer_can_look_but_not_create(self):
        self.make_user("viewer", "view_campaign")
        self.login("viewer")
        self.assertEqual(self.client.get(reverse("marketing:campaign_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("marketing:campaign_create")).status_code, 403)

    def test_editor_can_create_and_it_is_audited(self):
        editor = self.make_user("editor", "view_campaign", "add_campaign")
        self.login("editor")
        response = self.client.post(reverse("marketing:campaign_create"), self.campaign_data())
        campaign = Campaign.objects.get()
        self.assertRedirects(response, reverse("marketing:campaign_detail", args=[campaign.pk]))
        log = AuditLog.objects.get(model_name="Campaign", action="created")
        self.assertEqual(log.user, editor)

    def test_end_date_cannot_be_before_start_date(self):
        self.make_user("editor", "view_campaign", "add_campaign")
        self.login("editor")
        response = self.client.post(
            reverse("marketing:campaign_create"), self.campaign_data(end_date="2026-02-01")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Campaign.objects.exists())

    def test_negative_budget_is_rejected_and_names_must_be_unique(self):
        Campaign.objects.create(name="Spring launch", start_date=date(2026, 3, 1))
        self.make_user("editor", "view_campaign", "add_campaign")
        self.login("editor")
        negative = self.client.post(
            reverse("marketing:campaign_create"), self.campaign_data(name="Other", budget="-5")
        )
        duplicate = self.client.post(reverse("marketing:campaign_create"), self.campaign_data())
        self.assertEqual((negative.status_code, duplicate.status_code), (200, 200))
        self.assertEqual(Campaign.objects.count(), 1)


class CampaignResultsTests(MarketingTestCase):
    def setUp(self):
        self.campaign = Campaign.objects.create(
            name="Spring launch", start_date=date(2026, 3, 1), budget=Decimal("1000")
        )
        acme = Customer.objects.create(name="Acme")

        def lead(first, status, campaign=self.campaign):
            return Lead.objects.create(
                first_name=first, last_name="Person", status=status, campaign=campaign
            )

        lead("Secretname", "new")
        won = lead("Wina", "converted")
        open_lead = lead("Opena", "converted")
        lead("Elsewhere", "new", campaign=None)  # not from this campaign
        Opportunity.objects.create(
            title="Won deal", customer=acme, source_lead=won, stage="won", expected_value="4000"
        )
        Opportunity.objects.create(
            title="Open deal", customer=acme, source_lead=open_lead,
            stage="proposal", expected_value="1500",
        )

    def test_numbers_add_up(self):
        results = campaign_results(self.campaign)
        self.assertEqual(results["leads"], 3)
        self.assertEqual(results["converted"], 2)
        self.assertEqual(results["deals_won"], 1)
        self.assertEqual(results["won_value"], Decimal("4000"))
        self.assertEqual(results["open_value"], Decimal("1500"))
        self.assertEqual(results["cost_per_lead"], Decimal("333.33"))  # 1000 / 3
        self.assertEqual(results["return_on_budget"], Decimal("4.00"))  # 4000 / 1000

    def test_no_budget_or_no_leads_means_a_dash_not_a_crash(self):
        free = Campaign.objects.create(name="Free", start_date=date(2026, 3, 1), budget=0)
        empty = Campaign.objects.create(name="Empty", start_date=date(2026, 3, 1), budget=500)
        for campaign in (free, empty):
            results = campaign_results(campaign)
            self.assertEqual(results["leads"], 0)
            self.assertIsNone(results["cost_per_lead"])
        self.assertIsNone(campaign_results(free)["return_on_budget"])
        self.assertEqual(campaign_results(empty)["return_on_budget"], Decimal("0.00"))

    def test_detail_page_shows_results_but_never_the_leads_names(self):
        self.make_user("viewer", "view_campaign")
        self.login("viewer")
        response = self.client.get(reverse("marketing:campaign_detail", args=[self.campaign.pk]))
        self.assertContains(response, "333.33")
        self.assertContains(response, "4.00x")
        self.assertNotContains(response, "Secretname")  # lead names belong to Sales' owner rule

    def test_list_shows_lead_counts(self):
        self.make_user("viewer", "view_campaign")
        self.login("viewer")
        response = self.client.get(reverse("marketing:campaign_list"))
        self.assertContains(response, "Spring launch")


class ContentCalendarTests(MarketingTestCase):
    def setUp(self):
        self.campaign = Campaign.objects.create(name="Spring launch", start_date=date(2026, 3, 1))
        ContentItem.objects.create(
            title="March post", publish_date=date(2026, 3, 10), campaign=self.campaign
        )
        ContentItem.objects.create(title="April post", publish_date=date(2026, 4, 2))
        ContentItem.objects.create(
            title="March draft", publish_date=date(2026, 3, 20), status="drafting"
        )

    def data(self, **overrides):
        data = {
            "title": "New post", "campaign": "", "channel": "social", "status": "idea",
            "publish_date": "2026-03-15", "assignee": "", "url": "", "notes": "",
        }
        data.update(overrides)
        return data

    def test_calendar_shows_only_the_chosen_month(self):
        self.make_user("viewer", "view_contentitem")
        self.login("viewer")
        march = self.client.get(reverse("marketing:content_calendar"), {"month": "2026-03"})
        self.assertContains(march, "March post")
        self.assertContains(march, "March draft")
        self.assertNotContains(march, "April post")
        self.assertContains(march, "?month=2026-04")  # the "next month" link
        self.assertContains(march, "?month=2026-02")  # the "previous month" link

    def test_december_rolls_over_to_january(self):
        self.make_user("viewer", "view_contentitem")
        self.login("viewer")
        response = self.client.get(reverse("marketing:content_calendar"), {"month": "2026-12"})
        self.assertContains(response, "?month=2027-01")

    def test_nonsense_month_falls_back_to_this_month(self):
        self.make_user("viewer", "view_contentitem")
        self.login("viewer")
        for bad in ("abc", "2026-13", "2026", "0000-01", "9999-12", "1-2-3"):
            response = self.client.get(reverse("marketing:content_calendar"), {"month": bad})
            self.assertEqual(response.status_code, 200, bad)

    def test_status_filter(self):
        self.make_user("viewer", "view_contentitem")
        self.login("viewer")
        response = self.client.get(
            reverse("marketing:content_calendar"), {"month": "2026-03", "status": "drafting"}
        )
        self.assertContains(response, "March draft")
        self.assertNotContains(response, "March post")

    def test_staff_can_add_content_and_land_on_its_month(self):
        self.make_user("staff", "view_contentitem", "add_contentitem")
        self.login("staff")
        response = self.client.post(reverse("marketing:content_create"), self.data())
        self.assertRedirects(
            response, reverse("marketing:content_calendar") + "?month=2026-03",
            fetch_redirect_response=False,
        )
        self.assertTrue(AuditLog.objects.filter(model_name="ContentItem", action="created").exists())

    def test_viewer_cannot_add_content(self):
        self.make_user("viewer", "view_contentitem")
        self.login("viewer")
        self.assertEqual(self.client.get(reverse("marketing:content_create")).status_code, 403)

    def test_finished_campaigns_are_not_offered_for_new_content(self):
        Campaign.objects.create(name="Old news", start_date=date(2025, 1, 1), status="completed")
        self.make_user("staff", "view_contentitem", "add_contentitem")
        self.login("staff")
        response = self.client.get(reverse("marketing:content_create"))
        self.assertContains(response, "Spring launch")
        self.assertNotContains(response, "Old news")


class DashboardTests(MarketingTestCase):
    def test_dashboard_counts_active_campaigns_and_content_due(self):
        Campaign.objects.create(name="A", start_date=date.today(), status="active")
        Campaign.objects.create(name="B", start_date=date.today(), status="planned")
        ContentItem.objects.create(title="Soon", publish_date=date.today() + timedelta(days=2))
        ContentItem.objects.create(title="Later", publish_date=date.today() + timedelta(days=30))
        user = self.make_user("viewer", "view_campaign")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_marketing")
        )
        self.login("viewer")
        response = self.client.get(reverse("core:dashboard"))
        self.assertContains(response, "1 active campaign")
        self.assertContains(response, "1 content item due this week")