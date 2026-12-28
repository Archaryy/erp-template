from django.urls import path

from . import views

app_name = "stock"

urlpatterns = [
    path("", views.item_list, name="item_list"),
    path("new/", views.item_create, name="item_create"),
    path("movements/", views.movement_list, name="movement_list"),
    path("movements/<int:pk>/reverse/", views.movement_reverse, name="movement_reverse"),
    path("<int:pk>/", views.item_detail, name="item_detail"),
    path("<int:pk>/minimum/", views.item_edit, name="item_edit"),
    path("<int:pk>/move/", views.item_move, name="item_move"),
    path("<int:pk>/count/", views.item_count, name="item_count"),
    path("<int:pk>/remove/", views.item_remove, name="item_remove"),
]
