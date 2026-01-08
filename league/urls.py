from django.urls import path

from league import views


urlpatterns = [
    path("", views.home, name="home"),
    path("markets/", views.market_list, name="markets"),
    path("markets/<uuid:market_id>/", views.market_detail, name="market_detail"),
    path("markets/<uuid:market_id>/forecast/", views.market_forecast, name="market_forecast"),
    path("markets/<uuid:market_id>/close/", views.market_close, name="market_close"),
    path("markets/<uuid:market_id>/resolve/", views.market_resolve, name="market_resolve"),
    path("markets/<uuid:market_id>/void/", views.market_void, name="market_void"),
    path("leaderboard/", views.leaderboard, name="leaderboard"),
    path("me/", views.my_performance, name="my_performance"),
]

