from django import forms
from django.contrib.auth.models import User
from django.db.models import Q

from .models import Campaign, ContentItem


def marketing_people(current_pk=None):
    """People who can work in Marketing (plus whoever is already chosen)."""
    return (
        User.objects.filter(is_active=True)
        .filter(
            Q(is_superuser=True)
            | Q(groups__permissions__codename="access_marketing")
            | Q(user_permissions__codename="access_marketing")
            | Q(pk=current_pk)
        )
        .distinct()
        .order_by("username")
    )


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = [
            "name", "channel", "status", "start_date", "end_date",
            "budget", "owner", "description",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["owner"].queryset = marketing_people(self.instance.owner_id)


class ContentItemForm(forms.ModelForm):
    class Meta:
        model = ContentItem
        fields = [
            "title", "campaign", "channel", "status", "publish_date",
            "assignee", "url", "notes",
        ]
        widgets = {
            "publish_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = marketing_people(self.instance.assignee_id)
        # Finished campaigns aren't offered for new content (the current one stays).
        self.fields["campaign"].queryset = Campaign.objects.filter(
            ~Q(status=Campaign.Status.COMPLETED) | Q(pk=self.instance.campaign_id)
        )