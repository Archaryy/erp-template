from django.urls import path

from . import views

app_name = "marketing"

urlpatterns = [
    path("campaigns/", views.campaign_list, name="campaign_list"),
    path("campaigns/new/", views.campaign_create, name="campaign_create"),
    path("campaigns/<int:pk>/", views.campaign_detail, name="campaign_detail"),
    path("campaigns/<int:pk>/edit/", views.campaign_edit, name="campaign_edit"),
    path("campaigns/<int:pk>/capture/toggle/", views.capture_toggle, name="capture_toggle"),
    path("campaigns/<int:pk>/capture/regenerate/", views.capture_regenerate, name="capture_regenerate"),
    path("calendar/", views.content_calendar, name="content_calendar"),
    path("calendar/new/", views.content_create, name="content_create"),
    path("calendar/<int:pk>/edit/", views.content_edit, name="content_edit"),
]