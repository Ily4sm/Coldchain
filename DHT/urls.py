from django.contrib.auth.views import LogoutView
from django.urls import path

from . import api, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.ColdChainLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(next_page="login"), name="logout"),
    path("configuration/", views.configuration, name="configuration"),
    path("alerts/", views.alerts, name="alerts"),
    path("history/", views.history, name="history"),
    path("users/", views.users, name="users"),
    path("audit/", views.audit, name="audit"),

    # Original device/history API routes retained.
    path("list/", api.Dlist, name="dht-list"),
    path("post/", api.Dhtviews.as_view(), name="dht-create"),
    path("device/config/", api.DeviceConfigView.as_view(), name="device-config"),

    path("api/dashboard/", api.DashboardView.as_view(), name="api-dashboard"),
    path("api/configuration/", api.ConfigurationView.as_view(), name="api-configuration"),
    path("api/alerts/", api.AlertListView.as_view(), name="api-alerts"),
    path("api/alerts/<int:alert_id>/stop/", api.StopAlertView.as_view(), name="api-alert-stop"),
    path("api/history/", api.MeasurementHistoryView.as_view(), name="api-history"),
    path("api/audit/", api.AuditLogListView.as_view(), name="api-audit"),
    path("api/users/", api.UserListView.as_view(), name="api-users"),
    path("api/users/<int:user_id>/", api.UserDetailView.as_view(), name="api-user-detail"),
    path("export/csv/", api.export_measurements_csv, name="export-csv"),
]
