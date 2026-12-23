from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self):
        from django.contrib.auth.models import User

        from . import audit
        from .models import Attachment, CompanyProfile, Notification, TemporaryPassword

        audit.register(User, CompanyProfile, Notification, Attachment, TemporaryPassword)   # <- add every tracked model here
        audit.register_user_roles(User)