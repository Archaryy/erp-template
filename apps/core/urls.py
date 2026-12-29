from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("start/", views.start, name="start"),
    path("demo/login/", views.demo_login, name="demo_login"),
    path("setup/", views.setup, name="setup"),
    path("settings/", views.company_settings, name="company_settings"),
    path("branding/logo/<path:name>", views.company_logo, name="company_logo"),
    path("users/", views.user_list, name="user_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("users/<int:pk>/extra-access/", views.access_give, name="access_give"),
    path("extra-access/<int:pk>/stop/", views.access_stop, name="access_stop"),
    path("roles/", views.role_list, name="role_list"),
    path("roles/new/", views.role_create, name="role_create"),
    path("roles/<int:pk>/", views.role_edit, name="role_edit"),
    path("roles/<int:pk>/rename/", views.role_rename, name="role_rename"),
    path("roles/<int:pk>/reset/", views.role_reset, name="role_reset"),
    path("roles/<int:pk>/delete/", views.role_delete, name="role_delete"),
    path("notifications/", views.notification_list, name="notification_list"),
    path("notifications/read-all/", views.notification_read_all, name="notification_read_all"),
    path("notifications/<int:pk>/open/", views.notification_open, name="notification_open"),
    path("attachments/add/<int:content_type_id>/<int:object_id>/", views.attachment_add, name="attachment_add"),
    path("attachments/<int:pk>/", views.attachment_download, name="attachment_download"),
    path("attachments/<int:pk>/delete/", views.attachment_delete, name="attachment_delete"),
    path("import/<slug:key>/", views.csv_import, name="csv_import"),
    path("audit/", views.audit_list, name="audit_list"),
   ]
