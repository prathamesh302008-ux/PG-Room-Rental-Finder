from rest_framework.permissions import BasePermission, IsAuthenticated


class IsEmailVerified(IsAuthenticated):
    message = "Please verify your email address."

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return bool(
            request.user.is_admin
            or request.user.is_email_verified
        )


class IsCustomer(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == "TENANT"
        )


class IsOwner(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == "OWNER"
        )
