from django.contrib.auth import get_user_model
from rest_framework.permissions import BasePermission

from .models import UserProfile


def get_profile(user):
    profile, _ = UserProfile.objects.get_or_create(
        user=user,
        defaults={
            "role": UserProfile.ADMINISTRATOR if user.is_superuser else UserProfile.VIEWER
        },
    )
    return profile


def is_administrator(user):
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and (user.is_superuser or get_profile(user).role == UserProfile.ADMINISTRATOR)
    )


def is_technician(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False
    profile = get_profile(user)
    return profile.role == UserProfile.TECHNICIAN and profile.technician_level in (1, 2, 3)


def can_stop_alerts(user):
    return is_administrator(user) or is_technician(user)


class IsAdministrator(BasePermission):
    message = "L'accès administrateur est requis."

    def has_permission(self, request, view):
        return is_administrator(request.user)


class CanStopAlerts(BasePermission):
    message = "Seuls les administrateurs et les techniciens peuvent arrêter les alertes."

    def has_permission(self, request, view):
        return can_stop_alerts(request.user)
