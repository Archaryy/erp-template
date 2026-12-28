"""Module switches: which business modules this company uses. Core (users, settings,
audit log, notifications) is always on. A module that is off disappears from menus
and the dashboard, and every one of its pages answers "not found". Its data is kept,
so switching it back on brings everything back."""
from dataclasses import dataclass

from django.http import Http404


@dataclass(frozen=True)
class Module:
    label: str
    namespaces: tuple   # URL namespaces that belong to it (the app_name in its urls.py)
    needs: tuple = ()   # other modules it cannot work without


MODULES = {
    "hrd": Module("HRD", ("hrd",)),
    "sales": Module("Sales", ("sales",)),
    # Enquiries from campaigns become Sales leads, so Marketing needs Sales.
    "marketing": Module("Marketing", ("marketing", "capture"), needs=("sales",)),
    # Stock counts the products of the Sales price list.
    "stock": Module("Stock", ("stock",), needs=("sales",)),
    # Received goods go into Stock.
    "purchasing": Module("Purchasing", ("purchasing",), needs=("sales", "stock")),
    # The income in the report comes from Sales. Bills from Purchasing are optional.
    "accounting": Module("Accounting", ("accounting",), needs=("sales",)),
}
_BY_NAMESPACE = {ns: key for key, module in MODULES.items() for ns in module.namespaces}


def switches(company=None):
    """{"hrd": True, "sales": False, ...} for templates and views."""
    if company is None:
        from .models import CompanyProfile
        company = CompanyProfile.load()
    return {key: key not in company.modules_off for key in MODULES}


def is_on(key, company=None):
    return switches(company).get(key, True)  # an app that is not a switchable module is always on


def require(key):
    """For core views that serve a module's records (imports, attachments)."""
    if not is_on(key):
        raise Http404


def problems(on_keys):
    """Why this choice of modules cannot work, or [] when it can."""
    return [
        f"{MODULES[key].label} needs {MODULES[need].label}: turn {MODULES[need].label} on too, or {MODULES[key].label} off."
        for key in on_keys for need in MODULES[key].needs if need not in on_keys
    ]


class ModuleSwitchMiddleware:
    """Every page of a switched-off module answers 404, whoever asks."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        key = _BY_NAMESPACE.get(request.resolver_match.namespace)
        if key and not is_on(key):
            raise Http404
        return None
