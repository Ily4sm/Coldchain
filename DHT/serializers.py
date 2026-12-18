import math
import re

from django.contrib.auth import get_user_model, password_validation
from django.db import transaction
from rest_framework import serializers

from .models import Alert, AuditLog, CallAttempt, Dht11, RefrigeratorConfig, UserProfile
from .permissions import get_profile

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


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


class CallAttemptSerializer(serializers.ModelSerializer):
    phone_number = serializers.SerializerMethodField()

    class Meta:
        model = CallAttempt
        fields = [
            "id", "recipient_name", "phone_number", "technician_level", "provider",
            "status", "provider_reference", "error", "attempted_at",
        ]

    def get_phone_number(self, obj):
        if len(obj.phone_number) < 5:
            return "Non configuré"
        return f"{obj.phone_number[:4]}••••{obj.phone_number[-3:]}"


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
    call_attempts = CallAttemptSerializer(many=True, read_only=True)
    latest_measurement = DHT11serialize(read_only=True)

    class Meta:
        model = Alert
        fields = [
            "id", "created_at", "triggered_at", "last_escalation_at", "resolved_at",
            "last_measurement_at", "anomaly_type", "counter", "next_escalation_counter",
            "current_level", "status", "latest_measurement", "stopped_by", "stopped_at",
            "previous_alert_level", "stop_reason", "logs", "call_attempts",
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
    phone_number = serializers.CharField(
        source="profile.phone_number", required=False, allow_blank=True, max_length=16
    )

    class Meta:
        model = get_user_model()
        fields = [
            "id", "username", "email", "first_name", "last_name", "password", "is_active",
            "role", "technician_level", "phone_number", "date_joined",
        ]
        read_only_fields = ["id", "date_joined"]

    def validate_email(self, value):
        if value and get_user_model().objects.filter(email__iexact=value).exclude(
            pk=self.instance.pk if self.instance else None
        ).exists():
            raise serializers.ValidationError("Un compte utilise déjà cette adresse e-mail.")
        return value

    def validate_phone_number(self, value):
        if value and not PHONE_RE.fullmatch(value):
            raise serializers.ValidationError("Utilisez le format E.164, par exemple +212612345678.")
        return value

    def validate(self, attrs):
        profile = attrs.get("profile", {})
        role = profile.get("role", self.instance.profile.role if self.instance else UserProfile.TECHNICIAN)
        level = profile.get(
            "technician_level",
            self.instance.profile.technician_level if self.instance else None,
        )
        phone = profile.get(
            "phone_number", self.instance.profile.phone_number if self.instance else ""
        )
        if role == UserProfile.TECHNICIAN:
            if level not in (1, 2, 3):
                raise serializers.ValidationError({"technician_level": "Sélectionnez le niveau de technicien 1, 2 ou 3."})
            if not phone:
                raise serializers.ValidationError(
                    {"phone_number": "Un numéro de téléphone est requis pour les appels d'alerte."}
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
        profile.phone_number = profile_data.get("phone_number", "")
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
        if "phone_number" in profile_data:
            profile.phone_number = profile_data["phone_number"]
        if profile.role != UserProfile.TECHNICIAN:
            profile.technician_level = None
            profile.phone_number = ""
        profile.save()
        instance.profile = profile
        return instance
