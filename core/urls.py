from django.urls import path
from . import views

urlpatterns = [
    path('about/', views.about_view, name='about'),
    path('contact/', views.contact_view, name='contact'),
    path('privacy/', views.privacy_view, name='privacy'),
    path('cancellation-policy/', views.cancellation_policy_view, name='cancellation_policy'),
    path("admin-dashboard/", views.admin_dashboard, name="admin_dashboard"),
]
