from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from . import views


router = DefaultRouter()
router.register("properties", views.PropertyViewSet, basename="api-properties")
router.register("bookings", views.BookingViewSet, basename="api-bookings")
router.register("payments", views.PaymentViewSet, basename="api-payments")
router.register(
    "rent-invoices",
    views.RentInvoiceViewSet,
    basename="api-rent-invoices",
)
router.register("refunds", views.RefundViewSet, basename="api-refunds")
router.register("reviews", views.ReviewViewSet, basename="api-reviews")
router.register("favourites", views.FavoriteViewSet, basename="api-favourites")
router.register(
    "notifications",
    views.NotificationViewSet,
    basename="api-notifications",
)

urlpatterns = [
    path("auth/register/", views.RegistrationView.as_view(), name="register"),
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path(
        "auth/login/verify/",
        views.LoginOTPConfirmView.as_view(),
        name="login-otp-confirm",
    ),
    path(
        "auth/login/resend/",
        views.LoginOTPResendView.as_view(),
        name="login-otp-resend",
    ),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/profile/", views.ProfileView.as_view(), name="profile"),
    path(
        "auth/verification/email/",
        views.EmailVerificationRequestView.as_view(),
        name="email-verification",
    ),
    path(
        "auth/verification/email/confirm/",
        views.EmailVerificationConfirmView.as_view(),
        name="email-verification-confirm",
    ),
    path(
        "properties/categories/",
        views.PropertyCategoryView.as_view(),
        name="property-categories",
    ),
    path("extensions/", views.BookingExtensionListCreateView.as_view(), name="extensions"),
    path("payments/orders/", views.PaymentOrderView.as_view(), name="payment-order"),
    path(
        "payments/<int:payment_id>/verify/",
        views.PaymentVerifyView.as_view(),
        name="payment-verify",
    ),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "docs/",
        SpectacularSwaggerView.as_view(url_name="api:schema"),
        name="docs",
    ),
    path("", include(router.urls)),
]
