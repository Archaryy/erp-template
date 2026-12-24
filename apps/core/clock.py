"""The company's timezone: what "today" is, and how times are shown.

Every page runs in the timezone from Company settings. In code, use timezone.localdate()
for today, never date.today(): that one follows the server's own clock."""
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

REGIONS = ("Africa/", "America/", "Antarctica/", "Arctic/", "Asia/", "Atlantic/", "Australia/", "Europe/", "Indian/", "Pacific/")


@lru_cache(maxsize=1)
def known_timezones():
    return frozenset(available_timezones())


def default_timezone():
    """What a new install starts with, until an admin picks one."""
    return settings.TIME_ZONE


def validate_timezone(name):
    if name not in known_timezones():
        raise ValidationError("Pick a timezone from the list, e.g. Asia/Jakarta.")


def choices(current=""):
    """The names worth offering, plus the one in use (so saving never changes it by accident)."""
    names = {n for n in known_timezones() if n.startswith(REGIONS)} | {"UTC"}
    if current in known_timezones():
        names.add(current)
    return [(n, n.replace("_", " ")) for n in sorted(names)]


def company_zone():
    from .models import CompanyProfile

    name = CompanyProfile.load().timezone
    return ZoneInfo(name if name in known_timezones() else default_timezone())  # a bad value must not break every page


class CompanyTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with timezone.override(company_zone()):  # put back afterwards, whatever happens
            return self.get_response(request)
