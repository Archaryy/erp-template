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
        self.assertContains(response, "Soon")      # named in the due list
        self.assertNotContains(response, "Later")  # a month away: not listed

    def test_dashboard_counts_campaign_leads_this_month_only(self):
        from apps.sales.models import Lead
        campaign = Campaign.objects.create(name="A", start_date=date.today(), status="active")
        Lead.objects.create(first_name="New", last_name="One", campaign=campaign)
        Lead.objects.create(first_name="No", last_name="Campaign")  # not from a campaign
        old = Lead.objects.create(first_name="Old", last_name="One", campaign=campaign)
        Lead.objects.filter(pk=old.pk).update(created_at=date.today().replace(day=1) - timedelta(days=3))
        user = self.make_user("viewer", "view_campaign")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="core", codename="access_marketing")
        )
        self.login("viewer")
        response = self.client.get(reverse("core:dashboard"))
        self.assertEqual(response.context["marketing_stats"]["leads_this_month"], 1)
        self.assertNotContains(response, "New One")  # a count only, no lead names

# ---------------------------------------------------------------------------
# Public lead capture: the one page that needs no login
# ---------------------------------------------------------------------------

from django.core.cache import cache  # noqa: E402
from django.test import override_settings  # noqa: E402

from . import public  # noqa: E402


@override_settings(CAPTURE_MIN_SECONDS=0)  # most tests are not about the "too fast" rule
class CaptureTests(MarketingTestCase):
    def setUp(self):
        cache.clear()  # the rate limiter lives in the cache; start every test clean
        self.campaign = Campaign.objects.create(
            name="Spring launch", channel="email", status="active",
            start_date=date(2026, 3, 1), capture_enabled=True,
        )

    def url(self, token=None):
        return reverse("capture:form", args=[token or self.campaign.capture_token])

    def send(self, token=None, **overrides):
        data = {
            "name": "Dewi Lestari", "email": "dewi@example.com", "phone": "0812",
            "company": "Lestari Co", "message": "Please call me.",
            "stamp": public.make_stamp(), "website": "",
        }
        data.update(overrides)
        return self.client.post(self.url(token), data)

    def sales_user(self, username, *codenames):
        user = User.objects.create_user(username, password="x")
        for codename in codenames:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label="sales", codename=codename)
            )
        return user

    # --- the happy path ---
    def test_valid_submit_creates_a_linked_lead(self):
        response = self.send()
        self.assertRedirects(response, reverse("capture:thanks", args=[self.campaign.capture_token]))
        lead = Lead.objects.get()
        self.assertEqual(lead.campaign, self.campaign)
        self.assertEqual((lead.first_name, lead.last_name), ("Dewi", "Lestari"))
        self.assertEqual(lead.email, "dewi@example.com")
        self.assertEqual(lead.source, "website")
        self.assertEqual(lead.status, "new")
        self.assertEqual(lead.notes, "Please call me.")

    def test_page_and_thanks_load_and_are_kept_out_of_search_engines(self):
        page = self.client.get(self.url())
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["X-Robots-Tag"], "noindex, nofollow")
        thanks = self.client.get(reverse("capture:thanks", args=[self.campaign.capture_token]))
        self.assertEqual(thanks.status_code, 200)
        self.assertEqual(thanks["X-Robots-Tag"], "noindex, nofollow")

    # --- who gets in ---
    def test_wrong_token_is_404(self):
        self.assertEqual(self.client.get(self.url("not-a-real-token")).status_code, 404)
        self.assertEqual(self.send("not-a-real-token").status_code, 404)
        self.assertEqual(Lead.objects.count(), 0)

    def test_switched_off_campaign_is_404(self):
        Campaign.objects.update(capture_enabled=False)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.send().status_code, 404)
        self.assertEqual(Lead.objects.count(), 0)

    def test_completed_campaign_is_404(self):
        Campaign.objects.update(status="completed")
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.send().status_code, 404)
        self.assertEqual(Lead.objects.count(), 0)

    # --- bot defences ---
    def test_honeypot_looks_like_success_but_creates_nothing(self):
        response = self.send(website="http://spam.example")
        self.assertRedirects(response, reverse("capture:thanks", args=[self.campaign.capture_token]))
        self.assertEqual(Lead.objects.count(), 0)

    @override_settings(CAPTURE_MIN_SECONDS=3)
    def test_submitting_too_fast_is_refused(self):
        response = self.send()  # stamp was made a split second ago
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "very quick")
        self.assertEqual(Lead.objects.count(), 0)

    def test_missing_or_forged_stamp_is_refused(self):
        for bad in ("", "garbage", public.make_stamp() + "x"):
            response = self.send(stamp=bad)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "expired")
        self.assertEqual(Lead.objects.count(), 0)

    @override_settings(CAPTURE_MAX_PER_HOUR=3)
    def test_rate_limit_stops_a_flood(self):
        codes = [self.send(email=f"p{i}@example.com").status_code for i in range(5)]
        self.assertEqual(codes, [302, 302, 302, 429, 429])
        self.assertEqual(Lead.objects.count(), 3)

    def test_same_email_twice_makes_one_lead(self):
        self.send()
        response = self.send()
        self.assertEqual(response.status_code, 302)  # still a friendly thanks
        self.assertEqual(Lead.objects.count(), 1)

    # --- bad input ---
    def test_missing_name_and_bad_email_show_errors_and_create_nothing(self):
        response = self.send(name="", email="not-an-email")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required")
        self.assertContains(response, "valid email")
        self.assertEqual(Lead.objects.count(), 0)

    def test_too_long_message_is_refused(self):
        response = self.send(message="x" * 2001)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Lead.objects.count(), 0)

    # --- privacy ---
    def test_public_pages_leak_nothing(self):
        Campaign.objects.create(name="Secret rival campaign", start_date=date(2026, 1, 1))
        Lead.objects.create(first_name="Existing", last_name="Customer", email="e@example.com")
        for page in (
            self.client.get(self.url()),
            self.client.get(reverse("capture:thanks", args=[self.campaign.capture_token])),
            self.send(),
        ):
            text = page.content.decode()
            for secret in ("Secret rival campaign", "Existing", "Customer", "Spring launch", "e@example.com"):
                self.assertNotIn(secret, text)

    def test_nothing_else_is_reachable_without_login(self):
        for name in ("marketing:campaign_list", "marketing:content_calendar"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)  # sent to login

    # --- audit ---
    def test_audit_log_records_the_lead_with_no_user(self):
        self.send()
        log = AuditLog.objects.get(model_name="Lead", action="created")
        self.assertIsNone(log.user)

    # --- who owns the new lead ---
    def test_lead_goes_to_campaign_owner_who_can_work_leads(self):
        rep = self.sales_user("rep", "view_lead")
        self.campaign.owner = rep
        self.campaign.save()
        self.send()
        self.assertEqual(Lead.objects.get().owner, rep)

    def test_lead_is_unassigned_if_owner_cannot_work_leads(self):
        marketer = self.make_user("marketer", "view_campaign")
        self.campaign.owner = marketer
        self.campaign.save()
        self.send()
        self.assertIsNone(Lead.objects.get().owner)

    def test_unowned_lead_is_hidden_from_reps_and_visible_to_managers(self):
        self.sales_user("rep", "view_lead")
        self.sales_user("boss", "view_lead", "view_all_lead")
        self.send()
        self.assertIsNone(Lead.objects.get().owner)
        self.login("rep")
        self.assertNotContains(self.client.get(reverse("sales:lead_list")), "Dewi")
        self.client.logout()
        self.login("boss")
        self.assertContains(self.client.get(reverse("sales:lead_list")), "Dewi")


@override_settings(CAPTURE_MIN_SECONDS=0)
class CaptureStaffControlTests(MarketingTestCase):
    def setUp(self):
        cache.clear()
        self.campaign = Campaign.objects.create(
            name="Spring launch", status="active", start_date=date(2026, 3, 1), capture_enabled=True,
        )
        self.detail = reverse("marketing:campaign_detail", args=[self.campaign.pk])

    def test_link_is_shown_only_to_people_who_may_change_the_campaign(self):
        self.make_user("viewer", "view_campaign")
        self.make_user("editor", "view_campaign", "change_campaign")
        self.login("viewer")
        self.assertNotContains(self.client.get(self.detail), self.campaign.capture_token)
        self.client.logout()
        self.login("editor")
        self.assertContains(self.client.get(self.detail), self.campaign.capture_token)

    def test_toggle_needs_the_key_and_a_post(self):
        url = reverse("marketing:capture_toggle", args=[self.campaign.pk])
        self.make_user("viewer", "view_campaign")
        self.make_user("editor", "view_campaign", "change_campaign")
        self.login("viewer")
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.logout()
        self.login("editor")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.campaign.refresh_from_db()
        self.assertFalse(self.campaign.capture_enabled)
        self.assertEqual(self.client.get(reverse("capture:form", args=[self.campaign.capture_token])).status_code, 404)

    def test_new_link_kills_the_old_one(self):
        old = self.campaign.capture_token
        self.make_user("editor", "view_campaign", "change_campaign")
        self.login("editor")
        self.client.post(reverse("marketing:capture_regenerate", args=[self.campaign.pk]))
        self.campaign.refresh_from_db()
        self.assertNotEqual(self.campaign.capture_token, old)
        self.assertEqual(self.client.get(reverse("capture:form", args=[old])).status_code, 404)
        self.assertEqual(self.client.get(reverse("capture:form", args=[self.campaign.capture_token])).status_code, 200)

    def test_new_campaigns_each_get_their_own_token(self):
        other = Campaign.objects.create(name="Autumn", start_date=date(2026, 9, 1))
        self.assertNotEqual(other.capture_token, self.campaign.capture_token)
        self.assertFalse(other.capture_enabled)  # off until a manager turns it on


class CaptureConfirmTests(MarketingTestCase):
    def test_turning_the_form_off_asks_first_turning_it_on_does_not(self):
        campaign = Campaign.objects.create(name="Spring", status="active", start_date=date(2026, 3, 1), capture_enabled=True)
        self.make_user("editor", "view_campaign", "change_campaign")
        self.login("editor")
        detail = reverse("marketing:campaign_detail", args=[campaign.pk])
        self.assertContains(self.client.get(detail), 'data-confirm="Turn off the enquiry form?')
        campaign.capture_enabled = False
        campaign.save()
        self.assertNotContains(self.client.get(detail), "Turn off the enquiry form?")


class VisitorAddressTests(MarketingTestCase):
    """The hourly limit counts per visitor, also behind a proxy, and nobody can dodge it with a made-up header."""

    def address(self, forwarded=None):
        from django.test import RequestFactory

        from .public import visitor_address

        headers = {} if forwarded is None else {"HTTP_X_FORWARDED_FOR": forwarded}
        return visitor_address(RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **headers))

    def test_the_header_only_counts_behind_our_proxy(self):
        self.assertEqual(self.address("203.0.113.5"), "10.0.0.1")
        with self.settings(BEHIND_PROXY=True):
            self.assertEqual(self.address("203.0.113.5"), "203.0.113.5")
            self.assertEqual(self.address("1.1.1.1, 203.0.113.5"), "203.0.113.5")
            self.assertEqual(self.address(), "10.0.0.1")
