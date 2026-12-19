import math
import re
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model, password_validation
from django.db import transaction
from rest_framework import serializers

from .models import (
    Alert, AuditLog, Dht11, PushAttempt, PushSubscription, RefrigeratorConfig, UserProfile,
)
from .permissions import get_profile

BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")


class DHT11serialize(serializers.ModelSerializer):
    reading_id = serializers.CharField(
        max_length=100, required=False, allow_blank=False, allow_null=True, write_only=True
    )

    class Meta:
        model = Dht11
        fields = [
            "id", "temperature", "humidity", "date", "refrigerator", "status",
            "anomalies", "reading_id",
        ]
        read_only_fields = ["id", "date", "refrigerator", "status", "anomalies"]

    def validate_temperature(self, value):
        if not math.isfinite(value) or not -40 <= value <= 80:
            raise serializers.ValidationError("Saisissez une température finie entre -40 et 80 °C.")
        return value

    def validate_humidity(self, value):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise serializers.ValidationError("Saisissez une humidité finie entre 0 et 100 %.")
        return value


class RefrigeratorConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = RefrigeratorConfig
        fields = [
            "name", "min_temperature", "max_temperature", "min_humidity",
            "max_humidity", "measurement_interval_minutes", "updated_at",
        ]
        read_only_fields = ["updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Le nom du réfrigérateur est requis.")
        return value

    def validate_min_humidity(self, value):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise serializers.ValidationError("L'humidité doit être comprise entre 0 et 100 %.")
        return value

    def validate_max_humidity(self, value):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise serializers.ValidationError("L'humidité doit être comprise entre 0 et 100 %.")
        return value

    def validate(self, attrs):
        values = {
            field: attrs.get(field, getattr(self.instance, field, None))
            for field in ("min_temperature", "max_temperature", "min_humidity", "max_humidity")
        }
        for field in ("min_temperature", "max_temperature"):
            value = values[field]
            if value is None or not math.isfinite(value) or not -40 <= value <= 80:
                raise serializers.ValidationError({field: "Utilisez une valeur finie entre -40 et 80 °C."})
        if values["min_temperature"] >= values["max_temperature"]:
            raise serializers.ValidationError(
                {"max_temperature": "La température maximale doit être supérieure à la minimale."}
            )
        if values["min_humidity"] >= values["max_humidity"]:
            raise serializers.ValidationError(
                {"max_humidity": "L'humidité maximale doit être supérieure à la minimale."}
            )
        return attrs


class PushAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PushAttempt
        fields = [
            "id", "recipient_name", "endpoint", "technician_level", "provider",
            "status", "provider_reference", "error", "attempted_at",
        ]


class PushSubscriptionSerializer(serializers.ModelSerializer):
    endpoint = serializers.CharField(max_length=500, write_only=True)
    p256dh = serializers.CharField(max_length=200, write_only=True)
    auth = serializers.CharField(max_length=100, write_only=True)
    masked_endpoint = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = PushSubscription
        fields = [
            "id", "endpoint", "p256dh", "auth", "masked_endpoint",
            "is_active", "created_at", "last_seen_at",
        ]
        read_only_fields = ["id", "is_active", "created_at", "last_seen_at"]

    def get_masked_endpoint(self, obj):
        from .push import mask_endpoint
        return mask_endpoint(obj.endpoint)

    def validate_endpoint(self, value):
        value = value.strip()
        if len(value) > 500:
            raise serializers.ValidationError("Le point de terminaison push est trop long.")
        try:
            parsed = urlsplit(value)
        except ValueError:
            raise serializers.ValidationError("Point de terminaison push invalide.")
        if parsed.scheme == "https":
            pass
        elif parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
            pass
        else:
            raise serializers.ValidationError(
                "Le point de terminaison push doit utiliser HTTPS (HTTP localhost accepté pour le développement)."
            )
        if not parsed.hostname:
            raise serializers.ValidationError("Point de terminaison push invalide.")
        return value

    def validate_p256dh(self, value):
        value = value.strip()
        if not 20 <= len(value) <= 200 or not BASE64URL_RE.fullmatch(value):
            raise serializers.ValidationError("Clé publique push p256dh invalide.")
        return value

    def validate_auth(self, value):
        value = value.strip()
        if not 8 <= len(value) <= 100 or not BASE64URL_RE.fullmatch(value):
            raise serializers.ValidationError("Secret d'authentification push invalide.")
        return value


class AuditLogSerializer(serializers.ModelSerializer):
    actor = serializers.SerializerMethodField()
    alert_id = serializers.IntegerField(read_only=True)
    exposure_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "event_type", "alert_id", "exposure_id", "actor", "details", "created_at"]

    def get_actor(self, obj):
        if not obj.actor:
            return "Système"
        return obj.actor.get_full_name() or obj.actor.username


class AlertSerializer(serializers.ModelSerializer):
    stopped_by = serializers.SerializerMethodField()
    logs = AuditLogSerializer(many=True, read_only=True)
    push_attempts = PushAttemptSerializer(many=True, read_only=True)
    latest_measurement = DHT11serialize(read_only=True)

    class Meta:
        model = Alert
        fields = [
            "id", "created_at", "triggered_at", "last_escalation_at", "resolved_at",
            "last_measurement_at", "anomaly_type", "counter", "next_escalation_counter",
            "current_level", "status", "latest_measurement", "stopped_by", "stopped_at",
            "previous_alert_level", "stop_reason", "logs", "push_attempts",
        ]

    def get_stopped_by(self, obj):
        if not obj.stopped_by:
            return None
        return obj.stopped_by.get_full_name() or obj.stopped_by.username


class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=False)
    role = serializers.ChoiceField(choices=UserProfile.ROLE_CHOICES, source="profile.role")
    technician_level = serializers.ChoiceField(
        choices=[1, 2, 3], source="profile.technician_level", required=False, allow_null=True
    )
    push_subscriptions_count = serializers.SerializerMethodField()

    class Meta:
        model = get_user_model()
        fields = [
            "id", "username", "email", "first_name", "last_name", "password", "is_active",
            "role", "technician_level", "push_subscriptions_count", "date_joined",
        ]
        read_only_fields = ["id", "date_joined", "push_subscriptions_count"]

    def get_push_subscriptions_count(self, obj):
        annotated = getattr(obj, "active_push_subscription_count", None)
        if annotated is not None:
            return annotated
        return obj.push_subscriptions.filter(is_active=True).count()

    def validate_email(self, value):
        if value and get_user_model().objects.filter(email__iexact=value).exclude(
            pk=self.instance.pk if self.instance else None
        ).exists():
            raise serializers.ValidationError("Un compte utilise déjà cette adresse e-mail.")
        return value

    def validate(self, attrs):
        profile = attrs.get("profile", {})
        role = profile.get("role", self.instance.profile.role if self.instance else UserProfile.TECHNICIAN)
        level = profile.get(
            "technician_level",
            self.instance.profile.technician_level if self.instance else None,
        )
        if role == UserProfile.TECHNICIAN and level not in (1, 2, 3):
            raise serializers.ValidationError(
                {"technician_level": "Sélectionnez le niveau de technicien 1, 2 ou 3."}
            )
        if not self.instance and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Un mot de passe est requis."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        profile_data = validated_data.pop("profile", {})
        password = validated_data.pop("password")
        user = get_user_model()(**validated_data)
        password_validation.validate_password(password, user)
        user.set_password(password)
        user.save()
        profile = get_profile(user)
        profile.role = profile_data.get("role", UserProfile.TECHNICIAN)
        profile.technician_level = (
            profile_data.get("technician_level") if profile.role == UserProfile.TECHNICIAN else None
        )
        profile.save()
        user.profile = profile
        return user

    @transaction.atomic
    def update(self, instance, validated_data):
        profile_data = validated_data.pop("profile", {})
        password = validated_data.pop("password", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if password:
            password_validation.validate_password(password, instance)
            instance.set_password(password)
        instance.save()
        profile = get_profile(instance)
        if "role" in profile_data:
            profile.role = profile_data["role"]
        if "technician_level" in profile_data:
            profile.technician_level = profile_data["technician_level"]
        if profile.role != UserProfile.TECHNICIAN:
            profile.technician_level = None
        profile.save()
        instance.profile = profile
        return instance
