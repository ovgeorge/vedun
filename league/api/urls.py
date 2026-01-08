from django.urls import include, path
from rest_framework.routers import DefaultRouter

from league.api.views import MarketViewSet, MyPerformanceView, SeasonViewSet


router = DefaultRouter()
router.register(r"markets", MarketViewSet, basename="market")
router.register(r"seasons", SeasonViewSet, basename="season")


urlpatterns = [
    path("", include(router.urls)),
    path("users/me/performance", MyPerformanceView.as_view(), name="me-performance"),
]

