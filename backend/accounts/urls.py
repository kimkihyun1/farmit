from django.urls import path

from . import member_views, sales_views, views

urlpatterns = [
    path('auth/csrf', views.csrf, name='csrf'),
    path('auth/check-username', views.check_username, name='check-username'),
    path('auth/signup', views.signup, name='signup'),
    path('auth/login', views.login_view, name='login'),
    path('auth/logout', views.logout_view, name='logout'),
    path('auth/email-code', views.email_code_send, name='email-code'),
    path('auth/email-code/verify', views.email_code_verify, name='email-code-verify'),
    path('auth/find-username', views.find_username, name='find-username'),
    path('auth/password-reset', views.password_reset_request, name='password-reset'),
    path('auth/password-reset/confirm', views.password_reset_confirm, name='password-reset-confirm'),
    path('users/me', views.me, name='me'),
    path('ops/members', member_views.members, name='ops-members'),
    path('ops/members/<int:user_id>', member_views.member_detail, name='ops-member-detail'),
    path('sales', sales_views.sales, name='sales'),
    path('sales/summary', sales_views.sales_summary, name='sales-summary'),
    path('sales/<int:sale_id>', sales_views.sale_detail, name='sale-detail'),
]
