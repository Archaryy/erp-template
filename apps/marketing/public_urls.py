from django.urls import path

from . import public

app_name = "capture"

urlpatterns = [
    path("<str:token>/", public.capture, name="form"),
    path("<str:token>/thanks/", public.thanks, name="thanks"),
]
