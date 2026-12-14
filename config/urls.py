from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("django.contrib.auth.urls")),
    path("hrd/", include("apps.hrd.urls")),
    path("sales/", include("apps.sales.urls")),
    path("marketing/", include("apps.marketing.urls")),
    path("", include("apps.core.urls")),
]