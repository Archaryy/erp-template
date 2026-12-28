"""The PUBLIC lead-capture page: the only part of this ERP that needs no login.

Everything here must assume the visitor is a stranger, maybe a bot.
Rules this file follows:
  * never use request.user, never show any staff data;
  * a wrong, switched-off or finished campaign is a plain 404;
  * every POST counts toward a per-IP rate limit;
  * a hidden "honeypot" field and a signed timestamp catch simple bots;
  * the visitor can only ever CREATE one Lead, nothing else.
"""
import time
from datetime import timedelta

from django import forms
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.sales.models import Lead

from .models import Campaign

STAMP_SALT = "marketing.capture.stamp"


# --- settings with safe defaults (tests can override them) -------------------

def min_seconds():
    return getattr(settings, "CAPTURE_MIN_SECONDS", 3)


def max_per_hour():
    return getattr(settings, "CAPTURE_MAX_PER_HOUR", 5)


# --- the form ---------------------------------------------------------------

class CaptureForm(forms.Form):
    name = forms.CharField(max_length=100, label="Your name")
    email = forms.EmailField(max_length=254, label="Email")
    phone = forms.CharField(max_length=30, required=False, label="Phone (optional)")
    company = forms.CharField(max_length=200, required=False, label="Company (optional)")
    message = forms.CharField(
        max_length=2000, required=False, label="How can we help?",
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean_name(self):
        # One line only, extra spaces squeezed out.
        return " ".join(self.cleaned_data["name"].split())

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


# --- bot defences -----------------------------------------------------------

def make_stamp():
    """A signed 'the form was opened at this time' value, put in a hidden field."""
    return signing.dumps(time.time(), salt=STAMP_SALT)


def stamp_problem(value):
    """Return a message if the stamp is missing, forged, too old or too fresh."""
    try:
        opened_at = signing.loads(value or "", salt=STAMP_SALT, max_age=24 * 3600)
    except signing.BadSignature:  # also covers SignatureExpired
        return "This form has expired. Please check your details and send again."
    if time.time() - opened_at < min_seconds():
        return "That was very quick. Please check your details and send again."
    return None


def visitor_address(request):
    """The visitor's address. Behind our own proxy that is the last one in X-Forwarded-For: the proxy wrote it,
    everything before it comes from the visitor and can be made up."""
    if settings.BEHIND_PROXY:
        last = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if last:
            return last
    return request.META.get("REMOTE_ADDR", "unknown")


def over_rate_limit(request):
    """Count every POST from this address; True once it passes the hourly limit."""
    key = f"capture-rate:{visitor_address(request)}"
    cache.add(key, 0, 3600)
    return cache.incr(key) > max_per_hour()


# --- helpers ----------------------------------------------------------------

def open_campaign(token):
    """The campaign for this link, or 404. Unknown, switched off and completed all look the same."""
    return get_object_or_404(
        Campaign.objects.exclude(status=Campaign.Status.COMPLETED),
        capture_token=token, capture_enabled=True,
    )


def pick_owner(campaign):
    """Give the lead to the campaign owner only if they can actually work leads.

    Otherwise it stays unassigned: reps cannot see it, managers with
    'view_all_lead' can, and they hand it out.
    """
    owner = campaign.owner
    if owner and owner.is_active and owner.has_perm("sales.view_lead"):
        return owner
    return None


def quiet(response):
    """Headers for every public response: keep it out of search engines and caches."""
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Cache-Control"] = "no-store"
    return response


def create_lead(campaign, data):
    """Create the lead, unless this email already wrote in on this campaign in the last 24h."""
    recently = timezone.now() - timedelta(hours=24)
    if Lead.objects.filter(campaign=campaign, email__iexact=data["email"], created_at__gte=recently).exists():
        return None
    first, _, last = data["name"].partition(" ")
    return Lead.objects.create(
        first_name=first, last_name=last, company=data["company"], email=data["email"],
        phone=data["phone"], notes=data["message"],
        source=Lead.Source.WEBSITE, campaign=campaign, status=Lead.Status.NEW,
        owner=pick_owner(campaign),
    )


# --- the views --------------------------------------------------------------

@require_http_methods(["GET", "POST"])
def capture(request, token):
    campaign = open_campaign(token)
    form = CaptureForm()
    problem = None

    if request.method == "POST":
        if over_rate_limit(request):
            return quiet(HttpResponse("Too many submissions. Please try again later.", status=429, content_type="text/plain"))
        form = CaptureForm(request.POST)
        if request.POST.get("website"):
            # Honeypot: real people never see this field. Say thanks, create nothing.
            return redirect("capture:thanks", token=token)
        problem = stamp_problem(request.POST.get("stamp"))
        if form.is_valid() and problem is None:
            create_lead(campaign, form.cleaned_data)
            return redirect("capture:thanks", token=token)

    return quiet(render(request, "marketing/capture.html", {
        "form": form, "stamp": make_stamp(), "problem": problem,
    }))


def thanks(request, token):
    open_campaign(token)
    return quiet(render(request, "marketing/capture_thanks.html"))
