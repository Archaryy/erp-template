from django.apps import AppConfig


class MarketingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.marketing"
    verbose_name = "Marketing"

    def ready(self):
        from apps.core import audit

        audit.register(
            self.get_model("Campaign"),
            self.get_model("ContentItem"),
        )
