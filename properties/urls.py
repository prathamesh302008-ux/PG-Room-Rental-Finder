from django.urls import path
from . import views

urlpatterns = [
    path('', views.home_view, name='home'),
    path('rooms/', views.property_list_view, name='property_list'),
    path('rooms/<int:pk>/', views.property_detail_view, name='property_detail'),
    path('add-room/', views.add_property_view, name='add_property'),
    path('edit-room/<int:pk>/', views.edit_property_view, name='edit_property'),
    path('delete-room/<int:pk>/', views.delete_property_view, name='delete_property'),
    path('my-listings/', views.my_listings_view, name='my_listings'),
    path('owner/dashboard/', views.owner_dashboard_view, name='owner_dashboard'),
    path('rooms/<int:pk>/favorite/', views.toggle_favorite_view, name='toggle_favorite'),
    path('favorites/', views.favorites_view, name='favorites'),
    path('compare/', views.compare_view, name='compare'),
    path('rooms/<int:pk>/inquiry/', views.send_inquiry_view, name='send_inquiry'),
    path('rooms/<int:pk>/review/', views.create_review_view, name='create_review'),
    path('reviews/<int:pk>/edit/', views.edit_review_view, name='edit_review'),
    path('reviews/<int:pk>/delete/', views.delete_review_view, name='delete_review'),
    path('rooms/<int:pk>/visit/', views.request_visit_view, name='request_visit'),
    path('visits/', views.my_visits_view, name='my_visits'),
    path('visits/<int:pk>/<str:status>/', views.update_visit_view, name='update_visit'),
    path('notifications/', views.notifications_view, name='notifications'),
    
path("dashboard/", views.user_dashboard_view, name="user_dashboard"),

]
