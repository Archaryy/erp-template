from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import CampaignForm, ContentItemForm
from .models import Campaign, Channel, ContentItem, generate_token
from .results import campaign_results
from apps.core.pagination import keep_filters, paginate
from apps.core.params import whole_number

@login_required
@permission_required("marketing.view_campaign", raise_exception=True)
def campaign_list(request):
    campaigns = Campaign.objects.select_related("owner").annotate(lead_count=Count("leads")).order_by("-start_date", "name")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    channel = request.GET.get("channel", "")
    if q:
        campaigns = campaigns.filter(name__icontains=q)
    if status in Campaign.Status.values:
        campaigns = campaigns.filter(status=status)
    if channel in Channel.values:
        campaigns = campaigns.filter(channel=channel)
    page = paginate(request, campaigns)
    return render(request, "marketing/campaign_list.html", {
        "campaigns": page,
        "page": page,
        "filters": keep_filters(request),
        "statuses": Campaign.Status.choices,
        "channels": Channel.choices,
        "q": q, "status": status, "channel": channel,
    })


@login_required
@permission_required("marketing.view_campaign", raise_exception=True)
def campaign_detail(request, pk):
    campaign = get_object_or_404(Campaign.objects.select_related("owner"), pk=pk)
    context = {
        "campaign": campaign,
        "results": campaign_results(campaign),
        "content": campaign.content_items.select_related("assignee"),
    }
    # The public link is a secret-ish address: only people who may change the campaign see it.
    if request.user.has_perm("marketing.change_campaign"):
        context["capture_url"] = request.build_absolute_uri(
            reverse("capture:form", args=[campaign.capture_token])
        )
    return render(request, "marketing/campaign_detail.html", context)


@login_required
@permission_required("marketing.change_campaign", raise_exception=True)
@require_POST
def capture_toggle(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    campaign.capture_enabled = not campaign.capture_enabled
    campaign.save(update_fields=["capture_enabled"])
    messages.success(request, "Public form is now %s." % ("ON" if campaign.capture_enabled else "OFF"))
    return redirect("marketing:campaign_detail", pk=pk)


@login_required
@permission_required("marketing.change_campaign", raise_exception=True)
@require_POST
def capture_regenerate(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    campaign.capture_token = generate_token()
    campaign.save(update_fields=["capture_token"])
    messages.success(request, "New link created. The old link no longer works.")
    return redirect("marketing:campaign_detail", pk=pk)


@login_required
@permission_required("marketing.add_campaign", raise_exception=True)
def campaign_create(request):
    form = CampaignForm(request.POST or None, initial={"owner": request.user.pk, "start_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        campaign = form.save()
        messages.success(request, "Campaign created.")
        return redirect("marketing:campaign_detail", pk=campaign.pk)
    return render(request, "marketing/form.html", {
        "form": form, "title": "New campaign", "cancel_url": reverse("marketing:campaign_list"),
    })


@login_required
@permission_required("marketing.change_campaign", raise_exception=True)
@transaction.atomic
def campaign_edit(request, pk):
    # Locked while saving, so a change somebody else makes at the same moment is not undone.
    campaign = get_object_or_404(Campaign.objects.select_for_update(), pk=pk)
    form = CampaignForm(request.POST or None, instance=campaign)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Campaign updated.")
        return redirect("marketing:campaign_detail", pk=campaign.pk)
    return render(request, "marketing/form.html", {
        "form": form, "title": f"Edit {campaign.name}",
        "cancel_url": reverse("marketing:campaign_detail", args=[campaign.pk]),
    })


# ---------- Content calendar ----------

def month_bounds(text):
    """'2026-12' -> (first day of that month, first day of the next). Bad input -> this month."""
    try:
        year, month = (int(part) for part in text.split("-"))
        first = date(year, month, 1)
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    except (ValueError, OverflowError):
        first = timezone.localdate().replace(day=1)
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, following


@login_required
@permission_required("marketing.view_contentitem", raise_exception=True)
def content_calendar(request):
    first, following = month_bounds(request.GET.get("month", ""))
    previous = (first - timedelta(days=1)).replace(day=1)
    items = ContentItem.objects.filter(
        publish_date__gte=first, publish_date__lt=following
    ).select_related("campaign", "assignee")
    status = request.GET.get("status", "")
    if status in ContentItem.Status.values:
        items = items.filter(status=status)
    days = {}
    for item in items:
        days.setdefault(item.publish_date, []).append(item)
    return render(request, "marketing/content_calendar.html", {
        "days": sorted(days.items()),
        "month_label": first.strftime("%B %Y"),
        "previous_month": previous.strftime("%Y-%m"),
        "next_month": following.strftime("%Y-%m"),
        "this_month": first.strftime("%Y-%m"),
        "statuses": ContentItem.Status.choices,
        "status": status,
        "total": sum(len(day_items) for day_items in days.values()),
    })


@login_required
@permission_required("marketing.add_contentitem", raise_exception=True)
def content_create(request):
    initial = {"assignee": request.user.pk, "publish_date": timezone.localdate()}
    campaign_id = request.GET.get("campaign", "")
    if whole_number(campaign_id) and Campaign.objects.filter(pk=campaign_id).exists():
        initial["campaign"] = campaign_id
    form = ContentItemForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        messages.success(request, "Content item added.")
        return redirect(f"{reverse('marketing:content_calendar')}?month={item.publish_date:%Y-%m}")
    return render(request, "marketing/form.html", {
        "form": form, "title": "New content item",
        "cancel_url": reverse("marketing:content_calendar"),
    })


@login_required
@permission_required("marketing.change_contentitem", raise_exception=True)
def content_edit(request, pk):
    item = get_object_or_404(ContentItem, pk=pk)
    form = ContentItemForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        messages.success(request, "Content item updated.")
        return redirect(f"{reverse('marketing:content_calendar')}?month={item.publish_date:%Y-%m}")
    return render(request, "marketing/form.html", {
        "form": form, "title": f"Edit {item.title}",
        "cancel_url": reverse("marketing:content_calendar"),
    })