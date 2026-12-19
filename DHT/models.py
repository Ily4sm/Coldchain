from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class UserProfile(models.Model):
    ADMINISTRATOR = "administrator"
    TECHNICIAN = "technician"
    VIEWER = "viewer"
    ROLE_CHOICES = [
        (ADMINISTRATOR, "Administrator"),
        (TECHNICIAN, "Technician"),
        (VIEWER, "Read-only viewer"),
    ]
    LEVEL_CHOICES = [(1, "Level 1 — Supervisor"), (2, "Level 2"), (3, "Level 3")]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=VIEWER)
    technician_level = models.PositiveSmallIntegerField(
        choices=LEVEL_CHOICES, null=True, blank=True
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"


class RefrigeratorConfig(models.Model):
    """Singleton configuration for the laboratory's single refrigerator."""

    INTERVAL_CHOICES = [(1, "Every minute"), (5, "Every 5 minutes"),
                        (10, "Every 10 minutes"), (15, "Every 15 minutes")]

    name = models.CharField(max_length=100, default="Laboratory Refrigerator")
    min_temperature = models.FloatField(default=2.0)
    max_temperature = models.FloatField(default=8.0)
    min_humidity = models.FloatField(default=30.0)
    max_humidity = models.FloatField(default=60.0)
    measurement_interval_minutes = models.PositiveSmallIntegerField(
        choices=INTERVAL_CHOICES, default=1
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Refrigerator configuration"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def __str__(self):
        return self.name


class Dht11(models.Model):
    NORMAL = "normal"
    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    MULTIPLE = "multiple"
    STATUS_CHOICES = [
        (NORMAL, "Normal"),
        (TEMPERATURE, "Temperature anomaly"),
        (HUMIDITY, "Humidity anomaly"),
        (MULTIPLE, "Multiple anomalies"),
    ]

    temperature = models.FloatField()
    humidity = models.FloatField()
    date = models.DateTimeField(default=timezone.now, db_index=True)
    refrigerator = models.CharField(max_length=100, default="Laboratory Refrigerator")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=NORMAL)
    anomalies = models.JSONField(default=list, blank=True)
    reading_id = models.CharField(max_length=100, unique=True, null=True, blank=True)

    class Meta:
        ordering = ["-date"]
        indexes = [models.Index(fields=["date", "status"])]

    def __str__(self):
        return f"{self.temperature} °C / {self.humidity} %"


class Alert(models.Model):
    MONITORING = "monitoring"
    ACTIVE = "active"
    RESOLVED = "resolved"
    STOPPED = "stopped"
    STATUS_CHOICES = [
        (MONITORING, "Monitoring (below alert threshold)"),
        (ACTIVE, "Active"),
        (RESOLVED, "Resolved"),
        (STOPPED, "Stopped"),
    ]

    created_at = models.DateTimeField(default=timezone.now)
    triggered_at = models.DateTimeField(null=True, blank=True)
    last_escalation_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    last_measurement_at = models.DateTimeField(default=timezone.now)
    anomaly_type = models.CharField(max_length=20, choices=Dht11.STATUS_CHOICES)
    counter = models.PositiveIntegerField(default=0)
    next_escalation_counter = models.PositiveIntegerField(default=4)
    current_level = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=MONITORING)
    latest_measurement = models.ForeignKey(
        Dht11, on_delete=models.SET_NULL, null=True, blank=True, related_name="alerts"
    )
    stopped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="stopped_alerts"
    )
    stopped_at = models.DateTimeField(null=True, blank=True)
    previous_alert_level = models.PositiveSmallIntegerField(null=True, blank=True)
    stop_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return f"Alert #{self.pk} — {self.get_status_display()}"


class TemperatureExposure(models.Model):
    """A backend-timestamped episode outside the allowed temperature range."""

    started_at = models.DateTimeField(default=timezone.now)
    last_measurement_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveBigIntegerField(default=0)
    critical_at = models.DateTimeField(null=True, blank=True)
    has_data_gap = models.BooleanField(default=False)
    gap_seconds = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["ended_at", "critical_at"])]

    @property
    def product_must_be_discarded(self):
        return self.critical_at is not None

    def __str__(self):
        return f"Exposure from {self.started_at:%Y-%m-%d %H:%M} UTC"


class MonitoringState(models.Model):
    """Locked singleton that persists the current counter and open episodes."""

    counter = models.PositiveIntegerField(default=0)
    current_alert = models.ForeignKey(
        Alert, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="monitoring_states"
    )
    current_exposure = models.OneToOneField(
        TemperatureExposure, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="monitoring_state"
    )
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]


class AuditLog(models.Model):
    ALERT_CREATED = "alert.created"
    ALERT_ESCALATED = "alert.escalated"
    ALERT_STOPPED = "alert.stopped"
    ALERT_RESOLVED = "alert.resolved"
    EXPOSURE_STARTED = "exposure.started"
    EXPOSURE_RESOLVED = "exposure.resolved"
    EXPOSURE_DATA_GAP = "exposure.data_gap"
    PRODUCT_DISCARD = "product.discard"
    PUSH_ATTEMPT = "push.attempt"
    PUSH_TEST = "push.test"
    CONFIG_UPDATED = "config.updated"
    USER_CREATED = "user.created"
    USER_UPDATED = "user.updated"

    event_type = models.CharField(max_length=40, db_index=True)
    alert = models.ForeignKey(
        Alert, on_delete=models.SET_NULL, null=True, blank=True, related_name="logs"
    )
    exposure = models.ForeignKey(
        TemperatureExposure, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="logs"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="audit_events"
    )
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.event_type} at {self.created_at:%Y-%m-%d %H:%M:%S}"


class PushSubscription(models.Model):
    """One browser/device Web Push subscription belonging to a user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    last_seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["user", "is_active"]),
            models.Index(fields=["is_active", "user"]),
        ]

    def __str__(self):
        return f"{self.user.username} — {self.endpoint[:40]}…"


class PushAttempt(models.Model):
    PENDING = "pending"
    SENT = "sent"
    SIMULATED = "simulated"
    DISABLED = "disabled"
    FAILED = "failed"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (SENT, "Accepted by push service"),
        (SIMULATED, "Simulated — no real push sent"),
        (DISABLED, "Push alerts disabled"),
        (FAILED, "Failed"),
    ]

    escalation_event = models.ForeignKey(
        AuditLog, on_delete=models.CASCADE, related_name="push_attempts", null=True, blank=True
    )
    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name="push_attempts")
    subscription = models.ForeignKey(
        PushSubscription, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="attempts"
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="push_attempts"
    )
    recipient_name = models.CharField(max_length=150, blank=True)
    endpoint = models.CharField(max_length=255, blank=True)
    technician_level = models.PositiveSmallIntegerField()
    provider = models.CharField(max_length=30, default="webpush")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=PENDING)
    provider_reference = models.CharField(max_length=100, blank=True)
    provider_response = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    attempted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-attempted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["escalation_event", "subscription"],
                name="unique_push_per_escalation_subscription",
            )
        ]

    def __str__(self):
        return f"{self.get_status_display()} — {self.endpoint or 'no device'}"
