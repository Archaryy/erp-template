from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self):
        from django.contrib.auth.models import Group, User

        from . import audit
        from .models import Attachment, CompanyProfile, ExtraAccess, Notification, RoleStandard, TemporaryPassword

        audit.register(User, CompanyProfile, Notification, Attachment, TemporaryPassword)   # <- add every tracked model here
        audit.register(Group, ExtraAccess)
        audit.register(RoleStandard, hide={"keys"})  # what a role may do is logged on the role itself
        audit.register_user_roles(User)
        audit.register_keys(Group.permissions.through, User.user_permissions.through, ExtraAccess.permissions.through)