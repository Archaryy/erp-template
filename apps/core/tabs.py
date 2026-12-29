"""The tabs at the top of every page: one per module this person may open."""
from django.urls import reverse

from . import modules, role_keys

ADMIN_PAGES = ("user_", "role_", "access_", "audit_", "company_settings")
MY_PAGES = {"my_leave", "leave_create", "my_attendance", "my_payslips", "my_profile"}


def where(request, pages):
    """Which tab the open page belongs to."""
    match = request.resolver_match
    if match is None or match.url_name is None:
        return ""
    if match.namespace == "core":
        if match.url_name == "dashboard":
            return "home"
        return "admin" if match.url_name.startswith(ADMIN_PAGES) else ""
    if match.namespace == "hrd" and (match.url_name in MY_PAGES or "hrd" not in pages):
        return "me"  # an employee without HR rights only ever sees their own records there
    return match.namespace


def tabs(request):
    on = modules.switches()
    pages = role_keys.first_pages(request.user, on)
    found = [("home", "Home", "core:dashboard")]
    if on["hrd"]:
        found.append(("me", "Me", "hrd:my_leave"))
    found += [(key, modules.MODULES[key].label, page) for key, page in pages.items()]
    if request.user.has_perm("core.manage_users"):
        found.append(("admin", "Admin", "core:user_list"))
    here = where(request, pages)
    return [{"key": key, "label": label, "url": reverse(page), "here": key == here} for key, label, page in found]
