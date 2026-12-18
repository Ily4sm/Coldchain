import math
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import (
    Alert,
    AuditLog,
    Dht11,
    MonitoringState,
    RefrigeratorConfig,
    TemperatureExposure,
)
from .telephony import dispatch_escalation

EXPOSURE_CRITICAL_AFTER = timedelta(hours=10)
TEMPERATURE_ANOMALIES = {"temperature_too_low", "temperature_too_high"}


class AlertStateError(Exception):
    pass


def classify_measurement(temperature, humidity, config):
    anomalies = []
    if temperature < config.min_temperature:
        anomalies.append("temperature_too_low")
    elif temperature > config.max_temperature:
        anomalies.append("temperature_too_high")
    if humidity < config.min_humidity:
        anomalies.append("humidity_too_low")
    elif humidity > config.max_humidity:
        anomalies.append("humidity_too_high")

    has_temperature = any(code in TEMPERATURE_ANOMALIES for code in anomalies)
    has_humidity = any(code.startswith("humidity_") for code in anomalies)
    if has_temperature and has_humidity:
        status = Dht11.MULTIPLE
    elif has_temperature:
        status = Dht11.TEMPERATURE
    elif has_humidity:
        status = Dht11.HUMIDITY
    else:
        status = Dht11.NORMAL
    return status, anomalies


def _locked_singleton(model):
    return model.objects.select_for_update().get_or_create(pk=1)[0]


def _process_exposure(state, measurement, config, temperature_abnormal, timestamp):
    exposure = state.current_exposure
    if temperature_abnormal:
        if exposure is None or exposure.ended_at is not None:
            exposure = TemperatureExposure.objects.create(
                started_at=timestamp, last_measurement_at=timestamp
            )
            state.current_exposure = exposure
            AuditLog.objects.create(
                event_type=AuditLog.EXPOSURE_STARTED,
                exposure=exposure,
                alert=state.current_alert,
                created_at=timestamp,
                details={"measurement_id": measurement.id, "temperature": measurement.temperature},
            )
        else:
            gap = max(0, int((timestamp - exposure.last_measurement_at).total_seconds()))
            gap_threshold = max(config.measurement_interval_minutes * 60 * 3, 300)
            if gap > gap_threshold:
                exposure.has_data_gap = True
                exposure.gap_seconds += gap - gap_threshold
                AuditLog.objects.create(
                    event_type=AuditLog.EXPOSURE_DATA_GAP,
                    exposure=exposure,
                    alert=state.current_alert,
                    created_at=timestamp,
                    details={
                        "gap_seconds": gap,
                        "message": "Des mesures manquent ; la continuité est incertaine et l'exposition n'a pas été considérée comme sûre.",
                    },
                )

        exposure.last_measurement_at = timestamp
        exposure.duration_seconds = max(0, int((timestamp - exposure.started_at).total_seconds()))
        if (
            timestamp - exposure.started_at > EXPOSURE_CRITICAL_AFTER
            and exposure.critical_at is None
        ):
            exposure.critical_at = timestamp
            AuditLog.objects.create(
                event_type=AuditLog.PRODUCT_DISCARD,
                exposure=exposure,
                alert=state.current_alert,
                created_at=timestamp,
                details={
                    "message": "PRODUCT MUST BE DISCARDED",
                    "duration_seconds": exposure.duration_seconds,
                    "has_data_gap": exposure.has_data_gap,
                    "basis": "Exposition de l'air du réfrigérateur, et non mesure directe de la température à cœur du produit.",
                },
            )
        exposure.save()
    elif exposure is not None and exposure.ended_at is None:
        exposure.last_measurement_at = timestamp
        exposure.ended_at = timestamp
        exposure.duration_seconds = max(0, int((timestamp - exposure.started_at).total_seconds()))
        exposure.save()
        AuditLog.objects.create(
            event_type=AuditLog.EXPOSURE_RESOLVED,
            exposure=exposure,
            alert=state.current_alert,
            created_at=timestamp,
            details={"duration_seconds": exposure.duration_seconds},
        )
        state.current_exposure = None


def record_measurement(temperature, humidity, reading_id=None, recorded_at=None):
    """Record one reading and atomically advance all backend monitoring state."""
    if not math.isfinite(temperature) or not math.isfinite(humidity):
        raise ValueError("La température et l'humidité doivent être des nombres finis.")
    timestamp = recorded_at or timezone.now()
    if timezone.is_naive(timestamp):
        timestamp = timezone.make_aware(timestamp, timezone.utc)
    notification_event_ids = []

    with transaction.atomic():
        if reading_id:
            existing = Dht11.objects.filter(reading_id=reading_id).first()
            if existing:
                return existing, False

        config = _locked_singleton(RefrigeratorConfig)
        state = _locked_singleton(MonitoringState)
        status, anomalies = classify_measurement(temperature, humidity, config)
        measurement = Dht11.objects.create(
            temperature=temperature,
            humidity=humidity,
            date=timestamp,
            refrigerator=config.name,
            status=status,
            anomalies=anomalies,
            reading_id=reading_id or None,
        )
        temperature_abnormal = any(code in TEMPERATURE_ANOMALIES for code in anomalies)
        _process_exposure(state, measurement, config, temperature_abnormal, timestamp)

        if status == Dht11.NORMAL:
            state.counter = 0
            alert = state.current_alert
            if alert and alert.status in (Alert.MONITORING, Alert.ACTIVE):
                alert.status = Alert.RESOLVED
                alert.resolved_at = timestamp
                alert.last_measurement_at = timestamp
                alert.latest_measurement = measurement
                alert.save()
                AuditLog.objects.create(
                    event_type=AuditLog.ALERT_RESOLVED,
                    alert=alert,
                    created_at=timestamp,
                    details={"final_counter": alert.counter, "measurement_id": measurement.id},
                )
                state.current_alert = None
        else:
            alert = state.current_alert
            if alert is None or alert.status not in (Alert.MONITORING, Alert.ACTIVE):
                alert = Alert.objects.create(
                    created_at=timestamp,
                    last_measurement_at=timestamp,
                    anomaly_type=status,
                    latest_measurement=measurement,
                )
                state.current_alert = alert

            state.counter += 1
            alert.counter = state.counter
            alert.anomaly_type = status
            alert.last_measurement_at = timestamp
            alert.latest_measurement = measurement

            if state.counter == alert.next_escalation_counter:
                previous_level = alert.current_level
                if state.counter == 4:
                    level = 3
                elif state.counter == 7:
                    level = 2
                else:
                    # Level 1 is repeated every three abnormal readings while ignored.
                    level = 1
                alert.status = Alert.ACTIVE
                alert.current_level = level
                alert.triggered_at = alert.triggered_at or timestamp
                alert.last_escalation_at = timestamp
                alert.next_escalation_counter += 3
                event_type = (
                    AuditLog.ALERT_CREATED if previous_level == 0 else AuditLog.ALERT_ESCALATED
                )
                event = AuditLog.objects.create(
                    event_type=event_type,
                    alert=alert,
                    created_at=timestamp,
                    details={
                        "counter": state.counter,
                        "previous_level": previous_level,
                        "technician_level": level,
                        "anomaly_type": status,
                        "anomalies": anomalies,
                        "measurement_id": measurement.id,
                        "repeat_supervisor_notification": previous_level == 1 and level == 1,
                    },
                )
                notification_event_ids.append(event.id)
            alert.save()
        state.save()

    # Network calls happen only after the measurement and escalation are committed.
    for event_id in notification_event_ids:
        dispatch_escalation(event_id)
    return measurement, True


def stop_alert(alert_id, user, reason="", stopped_at=None):
    timestamp = stopped_at or timezone.now()
    with transaction.atomic():
        alert = Alert.objects.select_for_update().filter(id=alert_id).first()
        if not alert:
            raise Alert.DoesNotExist
        if alert.status != Alert.ACTIVE:
            raise AlertStateError("Seule une alerte active peut être arrêtée.")
        state = _locked_singleton(MonitoringState)
        previous_level = alert.current_level
        alert.status = Alert.STOPPED
        alert.stopped_by = user
        alert.stopped_at = timestamp
        alert.previous_alert_level = previous_level
        alert.stop_reason = reason.strip()
        alert.save()
        AuditLog.objects.create(
            event_type=AuditLog.ALERT_STOPPED,
            alert=alert,
            actor=user,
            created_at=timestamp,
            details={
                "previous_alert_level": previous_level,
                "counter_before_stop": state.counter,
                "reason": alert.stop_reason,
            },
        )
        # Stopping notifications never stops measurements or temperature exposure tracking.
        state.counter = 0
        if state.current_alert_id == alert.id:
            state.current_alert = None
        state.save()
    return alert
