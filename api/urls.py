# api/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import (
    TokenBlacklistView, TokenObtainPairView, TokenRefreshView, TokenVerifyView,
)

from . import views

router = DefaultRouter()
router.register("books", views.BookViewSet, basename="book")       # no queryset attr -> basename required
router.register("authors", views.AuthorViewSet)
router.register("publishers", views.PublisherViewSet)
router.register("categories", views.CategoryViewSet)
router.register("reviews", views.ReviewViewSet)
router.register("orders", views.OrderViewSet, basename="order")

urlpatterns = [
    path("auth/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/token/verify/", TokenVerifyView.as_view(), name="token_verify"),
    path("auth/token/blacklist/", TokenBlacklistView.as_view(), name="token_blacklist"),
    path("me/", views.MeView.as_view(), name="me"),
    path("", include(router.urls)),
]
