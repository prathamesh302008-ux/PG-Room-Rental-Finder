
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from django.shortcuts import render
from apps.accounts.views import admin_login_view


def terms_view(request):
    return render(request, "terms.html")


urlpatterns = [
    path("admin/login/", admin_login_view, name="admin-login-otp"),
    path("admin/", admin.site.urls),

    path("", include("apps.accounts.urls")),
    path("", include("core.urls")),
    path("customers/", include("apps.tenants.urls")),
    path("owners/", include("apps.owners.urls")),
    path("properties/", include("apps.properties.urls")),
    path("bookings/", include("apps.bookings.urls")),
    path("payments/", include("apps.payments.urls")),
    path("rent/", include(("apps.rent.urls", "rent"), namespace="rent")),
    path("chat/", include("apps.chat.urls")),
    path("reviews/", include("apps.reviews.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("subscriptions/", include("apps.subscriptions.urls")),
    path("api/", include(("apps.api.urls", "api"), namespace="api")),

    path("terms/", terms_view, name="terms"),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )
