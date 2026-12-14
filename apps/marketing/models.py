from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

import secrets

class Channel(models.TextChoices):
    EMAIL = "email", "Email"
    SOCIAL = "social", "Social media"
    ADS = "ads", "Paid ads"
    EVENT = "event", "Event"
    CONTENT = "content", "Content / SEO"
    REFERRAL = "referral", "Referral"
    OTHER = "other", "Other"

def generate_token():
    return secrets.token_urlsafe(16)

class Campaign(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        PAUSED = "paused", "Paused"
        COMPLETED = "completed", "Completed"
    
    name = models.CharField(max_length=200, unique=True)
    channel = models.CharField(choices=Channel.choices, default=Channel.OTHER)
    status = models.CharField(choices=Status.choices, default=Status.PLANNED)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    budget = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="campaigns")
    description = models.TextField(blank=True)
    capture_enabled = models.BooleanField(default=False)
    capture_token = models.CharField(max_length=32, unique=True, default=generate_token)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "name"]

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "The end date cannot be before the start date."})

    def __str__(self):
        return self.name


class ContentItem(models.Model):
    class Status(models.TextChoices):
        IDEA = "idea", "Idea"
        DRAFTING = "drafting", "Drafting"
        SCHEDULED = "scheduled", "Scheduled"
        PUBLISHED = "published", "Published"

    title = models.CharField(max_length=200)
    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, null=True, blank=True, related_name="content_items")
    channel = models.CharField(choices=Channel.choices, default=Channel.SOCIAL)
    status = models.CharField(choices=Status.choices, default=Status.IDEA)
    publish_date = models.DateField()
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="content_assigned")
    url = models.URLField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["publish_date", "title"]

    def __str__(self):
        return self.title