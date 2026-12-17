from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .models import (
    Alert,
    AuditLog,
    CallAttempt,
    Dht11,
    MonitoringState,
    RefrigeratorConfig,
    TemperatureExposure,
    UserProfile,
)


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    extra = 0


try:
    admin.site.unregister(get_user_model())
except admin.sites.NotRegistered:
    pass


@admin.register(get_user_model())
class ColdChainUserAdmin(UserAdmin):
    inlines = [UserProfileInline]


@admin.register(RefrigeratorConfig)
class RefrigeratorConfigAdmin(admin.ModelAdmin):
    list_display = ["name", "min_temperature", "max_temperature", "min_humidity", "max_humidity", "measurement_interval_minutes", "updated_at"]

    def has_add_permission(self, request):
        return not RefrigeratorConfig.objects.exists()


class ReadOnlyAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Dht11)
class Dht11Admin(ReadOnlyAdmin):
    list_display = ["date", "refrigerator", "temperature", "humidity", "status"]
    list_filter = ["status", "date"]
    search_fields = ["refrigerator", "reading_id"]


@admin.register(Alert)
class AlertAdmin(ReadOnlyAdmin):
    list_display = ["id", "created_at", "status", "anomaly_type", "counter", "current_level"]
    list_filter = ["status", "anomaly_type", "current_level"]


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "event_type", "alert", "actor"]
    list_filter = ["event_type", "created_at"]


@admin.register(CallAttempt)
class CallAttemptAdmin(ReadOnlyAdmin):
    list_display = ["attempted_at", "alert", "recipient_name", "technician_level", "provider", "status"]
    list_filter = ["provider", "status", "technician_level"]


@admin.register(TemperatureExposure)
class TemperatureExposureAdmin(ReadOnlyAdmin):
    list_display = ["started_at", "ended_at", "duration_seconds", "critical_at", "has_data_gap"]


admin.site.register(MonitoringState, ReadOnlyAdmin)
