from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from rest_framework.authentication import BaseAuthentication, SessionAuthentication


class UsernameOrEmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or password is None:
            return None
        User = get_user_model()
        try:
            user = User.objects.get(Q(username__iexact=username) | Q(email__iexact=username))
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None


class DeviceKeyAuthentication(BaseAuthentication):
    """Device endpoints use only X-Device-Key, never browser session credentials."""

    def authenticate(self, request):
        return None

    def authenticate_header(self, request):
        return "DeviceKey"


class APISessionAuthentication(SessionAuthentication):
    """Return 401 for anonymous API requests so the frontend can redirect to login."""

    def authenticate_header(self, request):
        return "Session"
