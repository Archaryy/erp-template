"""Temporary passwords: someone else chose it, so the owner must replace it at first login."""
from django.contrib.auth import views as auth_views
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from .models import TemporaryPassword


def require_new_password(user, *, by=None):
    """Mark the password as temporary (safe to call twice)."""
    TemporaryPassword.objects.update_or_create(user=user, defaults={"set_by": by})


def clear(user):
    TemporaryPassword.objects.filter(user=user).delete()  # the audit log still records it


def must_change(user):
    return user.is_authenticated and TemporaryPassword.objects.filter(user=user).exists()


class PasswordChangeView(auth_views.PasswordChangeView):
    """Django's own password page, plus: a successful change ends the temporary password."""

    def form_valid(self, form):
        response = super().form_valid(form)
        clear(self.request.user)
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["forced"] = must_change(self.request.user)
        return context


# Pages someone with a temporary password may still open.
ALLOWED_URL_NAMES = ["password_change", "password_change_done", "logout"]


class TemporaryPasswordMiddleware:
    """Sends anyone with a temporary password to the Password page, whatever they open."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        allowed = {reverse(name) for name in ALLOWED_URL_NAMES}
        logo_prefix = reverse("core:company_logo", args=["-"])[:-1]  # the logo shows on the password page
        if request.path not in allowed and not request.path.startswith(logo_prefix) and must_change(request.user):
            target = reverse("password_change")
            if request.headers.get("HX-Request"):
                # An htmx click: tell htmx to load the page, rather than swapping it into a box.
                response = HttpResponse(status=204)
                response["HX-Redirect"] = target
                return response
            return redirect(target)
        return self.get_response(request)
