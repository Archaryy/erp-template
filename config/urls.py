from django.contrib import admin
from django.urls import include, path

from apps.core.passwords import PasswordChangeView

urlpatterns = [
    path("admin/", admin.site.urls),
    # Our version first: it also ends a temporary password. Same name, so links don't change.
    path("accounts/password_change/", PasswordChangeView.as_view(), name="password_change"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("hrd/", include("apps.hrd.urls")),
    path("sales/", include("apps.sales.urls")),
    path("marketing/", include("apps.marketing.urls")),
    path("stock/", include("apps.stock.urls")),
    path("purchasing/", include("apps.purchasing.urls")),
    path("accounting/", include("apps.accounting.urls")),
    path("capture/", include("apps.marketing.public_urls")),  # PUBLIC, no login
    path("", include("apps.core.urls")),
]