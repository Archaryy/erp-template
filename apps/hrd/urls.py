from django.urls import path
from . import views

app_name = "hrd"

urlpatterns = [
    path("departments/", views.department_list, name="department_list"),
    path("departments/new/", views.department_create, name="department_create"),
    path("departments/<int:pk>/edit/", views.department_edit, name="department_edit"),
    path("positions/", views.position_list, name="position_list"),
    path("positions/new/", views.position_create, name="position_create"),
    path("positions/<int:pk>/edit/", views.position_edit, name="position_edit"),
    path("employees/", views.employee_list, name="employee_list"),
    path("employees/new/", views.employee_create, name="employee_create"),
    path("employees/position-options/", views.position_options, name="position_options"),
    path("employees/<int:pk>/", views.employee_detail, name="employee_detail"),
    path("employees/<int:pk>/edit/", views.employee_edit, name="employee_edit"),
    path("leave/types/", views.leavetype_list, name="leavetype_list"),
    path("leave/types/new/", views.leavetype_create, name="leavetype_create"),
    path("leave/types/<int:pk>/edit/", views.leavetype_edit, name="leavetype_edit"),
    path("leave/my/", views.my_leave, name="my_leave"),
    path("leave/new/", views.leave_create, name="leave_create"),
    path("leave/<int:pk>/cancel/", views.leave_cancel, name="leave_cancel"),
    path("leave/approvals/", views.leave_approvals, name="leave_approvals"),
    path("leave/<int:pk>/review/", views.leave_review, name="leave_review"),
    path("leave/all/", views.leave_all, name="leave_all"),
    path("attendance/", views.attendance_day, name="attendance_day"),
    path("attendance/month/", views.attendance_month, name="attendance_month"),
    path("attendance/employee/<int:pk>/", views.attendance_employee, name="attendance_employee"),
    path("attendance/employee/<int:pk>/add/", views.attendance_add, name="attendance_add"),
    path("attendance/<int:pk>/edit/", views.attendance_edit, name="attendance_edit"),
    path("attendance/my/", views.my_attendance, name="my_attendance"),
    path("attendance/check-in/", views.attendance_check_in, name="attendance_check_in"),
    path("attendance/check-out/", views.attendance_check_out, name="attendance_check_out"),
    path("me/", views.my_profile, name="my_profile"),
]
