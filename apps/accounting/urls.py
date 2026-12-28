from django.urls import path

from . import views

app_name = "accounting"

urlpatterns = [
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/new/", views.expense_create, name="expense_create"),
    path("expenses/<int:pk>/", views.expense_detail, name="expense_detail"),
    path("expenses/<int:pk>/pay/", views.expense_pay, name="expense_pay"),
    path("expenses/<int:pk>/void/", views.expense_void, name="expense_void"),
    path("payments/<int:pk>/reverse/", views.payment_reverse, name="payment_reverse"),
    path("report/", views.report, name="report"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
]
