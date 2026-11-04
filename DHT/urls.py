from django.urls import path
from .api import Dlist, Dhtviews
from .views import dashboard
urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("list/", Dlist, name="dht-list"),
    path("post/", Dhtviews.as_view(), name="dht-create"),
]