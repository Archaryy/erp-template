from django.conf import settings

from . import modules, tabs
from .models import CompanyProfile

def company(request):
    company = CompanyProfile.load()
    return {"company": company, "modules": modules.switches(company), "demo": settings.DEMO and company.is_demo}


def shell(request):
    """The tabs at the top. Worked out once, and only when a page shows them."""
    found = []

    def all_tabs():
        if not found and getattr(request, "user", None) is not None and request.user.is_authenticated:
            found.extend(tabs.tabs(request))
        return found

    return {"tabs": all_tabs, "tabs_here": lambda: next((tab["key"] for tab in all_tabs() if tab["here"]), "")}


def notifications(request):
    """The number on the bell. A function, so it only asks the database when a page really shows it."""
    def unread():
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return 0
        return user.notifications.filter(read_at__isnull=True).count()

    return {"unread_notifications": unread}
