import csv
import calendar
import json
from datetime import datetime, time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.crypto import constant_time_compare
from rest_framework import status as http_status
from rest_framework.decorators import api_view, authentication_classes, permission_classes, renderer_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import DeviceKeyAuthentication
from .models import (
    Alert, AuditLog, Dht11, MonitoringState, PushSubscription, RefrigeratorConfig,
    TemperatureExposure,
)
from .permissions import CanStopAlerts, IsAdministrator
from .push import (
    PushConfigurationError, alerts_provider, mask_endpoint, push_configured,
    send_test_notification,
)
from .serializers import (
    AlertSerializer,
    AuditLogSerializer,
    DHT11serialize,
    PushSubscriptionSerializer,
    RefrigeratorConfigSerializer,
    UserSerializer,
)
from .services import AlertStateError, record_measurement, stop_alert


class DeviceKeyPermission(BasePermission):
    message = "Un en-tête X-Device-Key valide est requis."

    def has_permission(self, request, view):
        configured_key = getattr(settings, "DEVICE_API_KEY", "")
        supplied_key = request.headers.get("X-Device-Key", "")
        return bool(configured_key and supplied_key and constant_time_compare(configured_key, supplied_key))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def Dlist(request):
    """Original history endpoint, retained with its {"data": [...]} contract."""
    all_data = Dht11.objects.all()
    data = DHT11serialize(all_data, many=True).data
    return Response({"data": data})


class Dhtviews(APIView):
    """Original /post/ endpoint, now authenticated and idempotent for device retries."""

    authentication_classes = [DeviceKeyAuthentication]
    permission_classes = [DeviceKeyPermission]

    def post(self, request):
        serializer = DHT11serialize(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            measurement, created = record_measurement(**serializer.validated_data)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        data = DHT11serialize(measurement).data
        config = RefrigeratorConfig.load()
        data["measurement_interval_seconds"] = config.measurement_interval_minutes * 60
        data["duplicate"] = not created
        return Response(data, status=http_status.HTTP_201_CREATED if created else http_status.HTTP_200_OK)


class DeviceConfigView(APIView):
    authentication_classes = [DeviceKeyAuthentication]
    permission_classes = [DeviceKeyPermission]

    def get(self, request):
        config = RefrigeratorConfig.load()
        return Response({
            "refrigerator": config.name,
            "measurement_interval_seconds": config.measurement_interval_minutes * 60,
            "measurement_interval_minutes": config.measurement_interval_minutes,
            "min_temperature": config.min_temperature,
            "max_temperature": config.max_temperature,
            "min_humidity": config.min_humidity,
            "max_humidity": config.max_humidity,
            "configuration_updated_at": config.updated_at,
        })


class DashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        config = RefrigeratorConfig.load()
        state = MonitoringState.load()
        latest = Dht11.objects.first()
        now = timezone.now()
        current_alert = state.current_alert
        if current_alert:
            current_alert = Alert.objects.prefetch_related("logs__actor", "push_attempts").get(
                pk=current_alert.pk
            )
        exposure = state.current_exposure
        exposure_data = None
        if exposure and exposure.ended_at is None:
            exposure_data = {
                "id": exposure.id,
                "started_at": exposure.started_at,
                "last_measurement_at": exposure.last_measurement_at,
                "duration_seconds": max(0, int((now - exposure.started_at).total_seconds())),
                "has_data_gap": exposure.has_data_gap,
                "gap_seconds": exposure.gap_seconds,
                "critical_at": exposure.critical_at,
            }
        critical = TemperatureExposure.objects.filter(critical_at__isnull=False).first()
        critical_data = None
        if critical:
            critical_data = {
                "exposure_id": critical.id,
                "message": "PRODUCT MUST BE DISCARDED",
                "critical_at": critical.critical_at,
                "duration_seconds": critical.duration_seconds,
                "has_data_gap": critical.has_data_gap,
            }
        seconds_since = max(0, int((now - latest.date).total_seconds())) if latest else None
        stale_after = max(config.measurement_interval_minutes * 60 * 3, 300)
        return Response({
            "server_time": now,
            "refrigerator": config.name,
            "latest_measurement": DHT11serialize(latest).data if latest else None,
            "seconds_since_measurement": seconds_since,
            "measurement_stale": seconds_since is None or seconds_since > stale_after,
            "stale_after_seconds": stale_after,
            "status": latest.status if latest else "no_data",
            "anomaly_counter": state.counter,
            "active_alert_count": Alert.objects.filter(status=Alert.ACTIVE).count(),
            "current_alert": AlertSerializer(current_alert).data if current_alert else None,
            "current_alert_level": current_alert.current_level if current_alert else 0,
            "temperature_exposure": exposure_data,
            "critical_event": critical_data,
            "configuration": RefrigeratorConfigSerializer(config).data,
            "push": {
                "mode": alerts_provider(),
                "enabled": push_configured() and alerts_provider() == "webpush",
                "subscriptions": request.user.push_subscriptions.filter(is_active=True).count(),
            },
        })


class ConfigurationView(APIView):
    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsAdministrator()]
        return [IsAuthenticated()]

    def get(self, request):
        return Response(RefrigeratorConfigSerializer(RefrigeratorConfig.load()).data)

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)

    def _update(self, request, partial):
        config = RefrigeratorConfig.load()
        old_values = RefrigeratorConfigSerializer(config).data
        serializer = RefrigeratorConfigSerializer(config, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        changed = {
            key: {"from": old_values.get(key), "to": value}
            for key, value in serializer.data.items()
            if key != "updated_at" and old_values.get(key) != value
        }
        if changed:
            AuditLog.objects.create(
                event_type=AuditLog.CONFIG_UPDATED,
                actor=request.user,
                details={"changes": changed},
            )
        return Response(serializer.data)


class AlertQuerysetMixin:
    def alerts_queryset(self):
        return Alert.objects.select_related("stopped_by", "latest_measurement").prefetch_related(
            Prefetch("logs", queryset=AuditLog.objects.select_related("actor")),
            "push_attempts",
        )


class AlertListView(AlertQuerysetMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = self.alerts_queryset()
        requested_status = request.query_params.get("status")
        if requested_status:
            valid_statuses = {choice[0] for choice in Alert.STATUS_CHOICES}
            if requested_status not in valid_statuses:
                raise ValidationError({"status": "État d'alerte inconnu."})
            queryset = queryset.filter(status=requested_status)
        return Response({
            "data": AlertSerializer(queryset, many=True).data,
            "active_count": Alert.objects.filter(status=Alert.ACTIVE).count(),
        })


class StopAlertView(APIView):
    permission_classes = [CanStopAlerts]

    def post(self, request, alert_id):
        try:
            alert = stop_alert(alert_id, request.user, request.data.get("reason", ""))
        except Alert.DoesNotExist:
            return Response({"detail": "Alerte introuvable."}, status=http_status.HTTP_404_NOT_FOUND)
        except AlertStateError as exc:
            return Response({"detail": str(exc)}, status=http_status.HTTP_400_BAD_REQUEST)
        alert = AlertQuerysetMixin().alerts_queryset().get(pk=alert.pk)
        return Response(AlertSerializer(alert).data)


class PushStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        subscriptions = request.user.push_subscriptions.filter(is_active=True).order_by("-updated_at")
        active_alerts = list(
            Alert.objects.filter(status=Alert.ACTIVE)
            .order_by("id")
            .values("id", "current_level", "counter", "anomaly_type", "triggered_at")[:10]
        )
        return Response({
            "mode": alerts_provider(),
            "enabled": push_configured() and alerts_provider() == "webpush",
            "configured": push_configured(),
            "vapid_public_key": getattr(settings, "WEBPUSH_VAPID_PUBLIC_KEY", ""),
            "subscriptions": [
                {
                    "id": item.id,
                    "endpoint": mask_endpoint(item.endpoint),
                    "created_at": item.created_at,
                    "last_seen_at": item.last_seen_at,
                }
                for item in subscriptions
            ],
            "subscription_count": subscriptions.count(),
            "active_alerts": active_alerts,
            "server_time": timezone.now(),
        })


class PushSubscribeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PushSubscriptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        now = timezone.now()
        subscription, created = PushSubscription.objects.update_or_create(
            endpoint=data["endpoint"],
            defaults={
                "user": request.user,
                "p256dh": data["p256dh"],
                "auth": data["auth"],
                "user_agent": (request.headers.get("User-Agent", "") or "")[:255],
                "is_active": True,
                "last_seen_at": now,
            },
        )
        return Response(
            PushSubscriptionSerializer(subscription).data,
            status=http_status.HTTP_201_CREATED if created else http_status.HTTP_200_OK,
        )


class PushUnsubscribeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        endpoint = str(request.data.get("endpoint", "")).strip()
        if not endpoint:
            raise ValidationError({"endpoint": "Le point de terminaison push est requis."})
        deleted, _ = PushSubscription.objects.filter(
            user=request.user, endpoint=endpoint
        ).delete()
        return Response({"deleted": deleted})


class PushTestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            result = send_test_notification(request.user)
        except PushConfigurationError as exc:
            return Response({"detail": str(exc)}, status=http_status.HTTP_400_BAD_REQUEST)
        return Response(result)


def _parse_filter_datetime(value, end_of_day=False):
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed is None:
        parsed_date = parse_date(value)
        if not parsed_date:
            raise ValidationError({"detail": f"Date non valide : {value}"})
        parsed = datetime.combine(parsed_date, time.max if end_of_day else time.min)
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


class MeasurementHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        start = _parse_filter_datetime(request.query_params.get("start"))
        end = _parse_filter_datetime(request.query_params.get("end"), end_of_day=True)
        if start and end and start > end:
            raise ValidationError({"detail": "La date de début doit précéder la date de fin."})
        queryset = Dht11.objects.all()
        if start:
            queryset = queryset.filter(date__gte=start)
        if end:
            queryset = queryset.filter(date__lte=end)
        try:
            page_size = min(200, max(1, int(request.query_params.get("page_size", 50))))
            page_number = max(1, int(request.query_params.get("page", 1)))
        except ValueError:
            raise ValidationError({"detail": "La page et la taille de page doivent être des nombres entiers."})
        paginator = Paginator(queryset, page_size)
        page = paginator.get_page(page_number)
        chart_measurements = list(reversed(list(queryset[:500])))
        return Response({
            "results": DHT11serialize(page.object_list, many=True).data,
            "count": paginator.count,
            "page": page.number,
            "num_pages": paginator.num_pages,
            "page_size": page_size,
            "chart_data": DHT11serialize(chart_measurements, many=True).data,
        })


class AuditLogListView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        queryset = AuditLog.objects.select_related("actor", "alert", "exposure")
        event_type = request.query_params.get("event_type")
        if event_type:
            queryset = queryset.filter(event_type=event_type)
        try:
            limit = min(500, max(1, int(request.query_params.get("limit", 200))))
        except ValueError:
            raise ValidationError({"limit": "La limite doit être un nombre entier."})
        return Response({"data": AuditLogSerializer(queryset[:limit], many=True).data})


class UserListView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        users = (
            get_user_model()
            .objects.select_related("profile")
            .annotate(
                active_push_subscription_count=Count(
                    "push_subscriptions",
                    filter=Q(push_subscriptions__is_active=True),
                )
            )
            .order_by("username")
        )
        return Response({"data": UserSerializer(users, many=True).data})

    def post(self, request):
        serializer = UserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        AuditLog.objects.create(
            event_type=AuditLog.USER_CREATED,
            actor=request.user,
            details={"managed_user": user.username, "role": user.profile.role},
        )
        return Response(UserSerializer(user).data, status=http_status.HTTP_201_CREATED)


class UserDetailView(APIView):
    permission_classes = [IsAdministrator]

    def get_object(self, user_id):
        return get_user_model().objects.select_related("profile").filter(pk=user_id).first()

    def patch(self, request, user_id):
        user = self.get_object(user_id)
        if not user:
            return Response({"detail": "Utilisateur introuvable."}, status=http_status.HTTP_404_NOT_FOUND)
        if user.is_superuser and not request.user.is_superuser:
            raise PermissionDenied("Seul un superutilisateur peut modifier ce compte.")
        if user == request.user and request.data.get("is_active") is False:
            raise ValidationError({"is_active": "Vous ne pouvez pas désactiver votre propre compte."})
        serializer = UserSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        AuditLog.objects.create(
            event_type=AuditLog.USER_UPDATED,
            actor=request.user,
            details={
                "managed_user": user.username,
                "updated_fields": sorted(request.data.keys()),
                "active": user.is_active,
                "role": user.profile.role,
            },
        )
        return Response(UserSerializer(user).data)


def _subtract_months(value, months):
    month_index = value.year * 12 + value.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


class CSVRenderer(BaseRenderer):
    """Content negotiation support; the view itself writes the CSV HttpResponse."""

    media_type = "text/csv"
    format = "csv"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if isinstance(data, (str, bytes)):
            return data
        return json.dumps(data).encode("utf-8")


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@renderer_classes([JSONRenderer, CSVRenderer])
def export_measurements_csv(request):
    try:
        months = int(request.query_params.get("period", 1))
    except ValueError:
        months = 0
    if months not in (1, 3, 6, 12):
        return Response(
            {"detail": "La période doit être de 1, 3, 6 ou 12 mois."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )
    now = timezone.now()
    start = _subtract_months(now, months)
    measurements = Dht11.objects.filter(date__gte=start, date__lte=now).order_by("date")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="coldchain_measurements_{months}_months.csv"'
    )
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow([
        "Horodatage (UTC)", "Réfrigérateur", "Température (°C)", "Humidité (%)",
        "État", "Anomalies",
    ])
    for measurement in measurements.iterator():
        writer.writerow([
            measurement.date.isoformat(),
            measurement.refrigerator,
            measurement.temperature,
            measurement.humidity,
            {
                Dht11.NORMAL: "Normal",
                Dht11.TEMPERATURE: "Anomalie de température",
                Dht11.HUMIDITY: "Anomalie d'humidité",
                Dht11.MULTIPLE: "Anomalies multiples",
            }.get(measurement.status, measurement.status),
            "; ".join(measurement.anomalies),
        ])
    return response
