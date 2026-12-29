from django.conf import settings

from . import modules
from .models import CompanyProfile

def company(request):
    company = CompanyProfile.load()
    return {"company": company, "modules": modules.switches(company), "demo": settings.DEMO and company.is_demo}


def notifications(request):
    """The number on the bell. A function, so it only asks the database when a page really shows it."""
    def unread():
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return 0
        return user.notifications.filter(read_at__isnull=True).count()

    return {"unread_notifications": unread}
