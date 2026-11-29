from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAdminOrReadOnly(BasePermission):
    """Anyone can read; only staff can write."""

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or bool(request.user and request.user.is_staff)


class IsCustomer(BasePermission):
    """Writes need a logged-in user that is linked to a Customer."""

    message = "Only customer accounts can do this."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return request.user.is_authenticated and hasattr(request.user, "customer")


class IsOwnerOrReadOnly(BasePermission):
    """Object level: only the customer who wrote it can change it."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.customer.user_id == request.user.id
