"""Free PWA Web Push alerts (VAPID) dispatched after escalation events commit."""

import json
import urllib.parse

from django.conf import settings
from django.db import transaction
from django.utils import timezone

try:
    from pywebpush import WebPushException, webpush
except ImportError:  # pragma: no cover - dependency is listed in requirements.txt
    webpush = None

    class WebPushException(Exception):
        pass

from .models import AuditLog, PushAttempt, PushSubscription, RefrigeratorConfig, UserProfile


class PushConfigurationError(Exception):
    pass


def alerts_provider():
    return getattr(settings, "ALERTS_PROVIDER", "disabled").strip().lower() or "disabled"


def push_configured():
    return bool(
        getattr(settings, "WEBPUSH_VAPID_PUBLIC_KEY", "").strip()
        and getattr(settings, "WEBPUSH_VAPID_PRIVATE_KEY", "").strip()
    )


def push_enabled():
    return alerts_provider() == "webpush" and push_configured()


def mask_endpoint(value):
    """Return a non-reversible-enough label for logs/API; never expose the push token."""
    value = (value or "").strip()
    if not value:
        return "Non configuré"
    try:
        host = urllib.parse.urlsplit(value).hostname or ""
    except ValueError:
        host = ""
    tail = value[-6:] if len(value) > 6 else ""
    if host:
        return f"{host}/…{tail}" if tail else host
    return f"…{tail}" if tail else "Appareil"


def _attempt_payload(attempt):
    alert = attempt.alert
    config = RefrigeratorConfig.load()
    is_new = attempt.escalation_event and attempt.escalation_event.event_type == AuditLog.ALERT_CREATED
    title = "ColdChain — Nouvelle alerte" if is_new else "ColdChain — Escalade d'alerte"
    body = (
        f"Alerte n°{alert.id} · Niveau {attempt.technician_level} · "
        f"T={alert.counter} · {config.name}"
    )
    return {
        "title": title,
        "body": body,
        "tag": f"coldchain-alert-{alert.id}",
        "alert_id": alert.id,
        "level": attempt.technician_level,
        "counter": alert.counter,
        "url": f"/alerts/?alert={alert.id}",
        "requireInteraction": True,
        "timestamp": int(timezone.now().timestamp() * 1000),
    }


def _send_webpush(subscription, payload):
    if webpush is None:
        raise PushConfigurationError("Le paquet pywebpush n'est pas installé.")
    subject = getattr(settings, "WEBPUSH_VAPID_SUBJECT", "mailto:admin@example.com").strip()
    return webpush(
        subscription_info={
            "endpoint": subscription.endpoint,
            "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
        },
        data=json.dumps(payload, ensure_ascii=False),
        vapid_private_key=getattr(settings, "WEBPUSH_VAPID_PRIVATE_KEY", "").strip(),
        vapid_claims={"sub": subject or "mailto:admin@example.com"},
        ttl=int(getattr(settings, "WEBPUSH_TTL_SECONDS", 3600)),
        timeout=10,
        headers={"Urgency": "high"},
    )


def _send_attempt(subscription, attempt):
    try:
        response = _send_webpush(subscription, _attempt_payload(attempt))
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        attempt.status = PushAttempt.FAILED
        attempt.provider_response = {"http_status": status_code} if status_code else {}
        suffix = f" (HTTP {status_code})" if status_code else ""
        attempt.error = f"Le service push a refusé la notification{suffix}."
        return
    except Exception as exc:  # Network/timeout: uncertain, no automatic retry.
        attempt.status = PushAttempt.FAILED
        attempt.provider_response = {"network_error": type(exc).__name__}
        attempt.error = (
            "Échec de la requête vers le service push ; l'aboutissement est incertain "
            f"({type(exc).__name__})."
        )
        return
    status_code = getattr(response, "status_code", 201)
    attempt.status = PushAttempt.SENT
    attempt.provider_response = {"http_status": status_code, "accepted": True}
    attempt.error = (
        "Notification acceptée par le service push ; l'affichage et la lecture sur "
        "l'appareil ne sont pas confirmés."
    )


def _save_audit(attempt):
    details = {
        "push_attempt_id": attempt.id,
        "status": attempt.status,
        "provider": attempt.provider,
        "recipient": attempt.recipient_name or "Non attribué",
        "technician_level": attempt.technician_level,
        "endpoint": attempt.endpoint,
        "message": attempt.error or "Le service push a accepté la notification.",
    }
    if attempt.provider_reference:
        details["provider_reference"] = attempt.provider_reference
    AuditLog.objects.create(
        event_type=AuditLog.PUSH_ATTEMPT,
        alert=attempt.alert,
        created_at=timezone.now(),
        details=details,
    )


def _dispatch_to_subscription(event, subscription, provider):
    defaults = {
        "alert": event.alert,
        "recipient": subscription.user,
        "recipient_name": (subscription.user.get_full_name() or subscription.user.username),
        "endpoint": mask_endpoint(subscription.endpoint),
        "technician_level": event.details.get("technician_level", event.alert.current_level),
        "provider": "webpush",
    }
    with transaction.atomic():
        attempt, created = PushAttempt.objects.get_or_create(
            escalation_event=event, subscription=subscription, defaults=defaults
        )
        if not created or attempt.status != PushAttempt.PENDING:
            return attempt

        if provider == "disabled":
            attempt.status = PushAttempt.DISABLED
            attempt.error = (
                "Les alertes push sont désactivées. Définissez ALERTS_PROVIDER=webpush "
                "et configurez les clés VAPID."
            )
        elif provider == "simulation":
            attempt.status = PushAttempt.SIMULATED
            attempt.provider_reference = f"simulated-{attempt.id}"
            attempt.provider_response = {"simulation": True, "real_push_sent": False}
            attempt.error = "SIMULATION UNIQUEMENT — aucune notification push réelle n'a été envoyée."
        elif provider == "webpush":
            if not push_configured():
                attempt.status = PushAttempt.FAILED
                attempt.error = "Les clés VAPID publiques/privées ne sont pas configurées."
            else:
                _send_attempt(subscription, attempt)
        else:
            attempt.status = PushAttempt.FAILED
            attempt.error = f"Fournisseur d'alertes non pris en charge : {provider}"

        attempt.save()
        _save_audit(attempt)
        return attempt


def dispatch_escalation(event_id):
    """Dispatch push alerts for one escalation event; uniqueness prevents duplicates."""
    event = AuditLog.objects.select_related("alert").filter(id=event_id).first()
    if not event or not event.alert:
        return []
    provider = alerts_provider()
    level = event.details.get("technician_level", event.alert.current_level)
    subscriptions = list(
        PushSubscription.objects.filter(
            is_active=True,
            user__is_active=True,
            user__profile__role=UserProfile.TECHNICIAN,
            user__profile__technician_level=level,
        )
        .select_related("user", "user__profile")
        .order_by("user_id", "id")
    )
    if not subscriptions:
        # Push is optional: stay silent when no device is subscribed.
        return []
    return [_dispatch_to_subscription(event, subscription, provider) for subscription in subscriptions]


def send_test_notification(user):
    """Send a test push to the user's active devices without creating an alert."""
    provider = alerts_provider()
    if provider == "disabled":
        raise PushConfigurationError(
            "Les alertes push sont désactivées. Définissez ALERTS_PROVIDER=webpush "
            "et configurez les clés VAPID."
        )
    if provider not in ("simulation", "webpush"):
        raise PushConfigurationError(
            f"Fournisseur d'alertes non pris en charge : {provider}. "
            "Utilisez ALERTS_PROVIDER=disabled, simulation ou webpush."
        )
    if provider == "webpush" and not push_configured():
        raise PushConfigurationError("Les clés VAPID publiques/privées ne sont pas configurées.")
    subscriptions = list(user.push_subscriptions.filter(is_active=True))
    if not subscriptions:
        raise PushConfigurationError(
            "Aucun appareil n'est abonné sur ce compte. Activez d'abord les alertes sur cet appareil."
        )
    payload = {
        "title": "ColdChain — Test de notification",
        "body": "Les alertes d'urgence ColdChain sont opérationnelles sur cet appareil.",
        "tag": "coldchain-test",
        "url": "/",
        "requireInteraction": False,
        "timestamp": int(timezone.now().timestamp() * 1000),
    }
    result = {"sent": 0, "failed": 0, "simulated": 0, "subscriptions": len(subscriptions)}
    for subscription in subscriptions:
        if provider == "simulation":
            result["simulated"] += 1
            continue
        try:
            _send_webpush(subscription, payload)
        except Exception:
            result["failed"] += 1
        else:
            result["sent"] += 1
    AuditLog.objects.create(
        event_type=AuditLog.PUSH_TEST,
        actor=user,
        details={"provider": provider, **result},
    )
    return result
