import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import AuditLog, CallAttempt, UserProfile

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def _save_audit(attempt):
    AuditLog.objects.create(
        event_type=AuditLog.CALL_ATTEMPT,
        alert=attempt.alert,
        created_at=timezone.now(),
        details={
            "call_attempt_id": attempt.id,
            "status": attempt.status,
            "provider": attempt.provider,
            "recipient": attempt.recipient_name or "Unassigned",
            "technician_level": attempt.technician_level,
            "simulated": attempt.status == CallAttempt.SIMULATED,
            "message": attempt.error or "Provider accepted the call request.",
        },
    )


def _twilio_call(attempt):
    account_sid = getattr(settings, "TWILIO_ACCOUNT_SID", "")
    auth_token = getattr(settings, "TWILIO_AUTH_TOKEN", "")
    from_number = getattr(settings, "TWILIO_FROM_NUMBER", "")
    if not all((account_sid, auth_token, from_number)):
        raise ValueError("Twilio credentials or TWILIO_FROM_NUMBER are not configured.")

    message = (
        f"Cold Chain alert {attempt.alert_id}. Escalation to technician level "
        f"{attempt.technician_level}. Check the laboratory refrigerator dashboard immediately."
    )
    twiml = f"<Response><Say voice=\"alice\">{message}</Say></Response>"
    payload = urllib.parse.urlencode(
        {"To": attempt.phone_number, "From": from_number, "Twiml": twiml}
    ).encode()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls.json"
    request = urllib.request.Request(url, data=payload, method="POST")
    credentials = base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()
    request.add_header("Authorization", f"Basic {credentials}")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")

    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read().decode())
            attempt.status = CallAttempt.INITIATED
            attempt.provider_reference = body.get("sid", "")
            attempt.provider_response = {
                "sid": body.get("sid"),
                "status": body.get("status"),
                "direction": body.get("direction"),
            }
            attempt.error = "Provider accepted the request; call completion is not yet confirmed."
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:2000]
        attempt.status = CallAttempt.FAILED
        attempt.provider_response = {"http_status": exc.code, "response": body}
        attempt.error = f"Twilio rejected the call request (HTTP {exc.code})."
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        # Do not retry automatically: a timeout may still have created a provider call.
        attempt.status = CallAttempt.FAILED
        attempt.error = f"Twilio request failed; delivery is uncertain: {exc}"


def _dispatch_to_recipient(event, recipient, provider):
    defaults = {
        "alert": event.alert,
        "recipient_name": recipient.get_full_name() or recipient.username if recipient else "Unassigned",
        "phone_number": recipient.profile.phone_number if recipient else "",
        "technician_level": event.details.get("technician_level", event.alert.current_level),
        "provider": provider,
    }
    with transaction.atomic():
        attempt, created = CallAttempt.objects.get_or_create(
            escalation_event=event, recipient=recipient, defaults=defaults
        )
        if not created or attempt.status != CallAttempt.PENDING:
            return attempt

        if not recipient:
            attempt.status = CallAttempt.FAILED
            attempt.error = "No active technician is assigned to this escalation level."
        elif not PHONE_RE.fullmatch(attempt.phone_number):
            attempt.status = CallAttempt.FAILED
            attempt.error = "The technician has no valid E.164 telephone number (for example +212612345678)."
        elif provider == "disabled":
            attempt.status = CallAttempt.DISABLED
            attempt.error = "Real calls are disabled. Configure TELEPHONY_PROVIDER=twilio and valid credentials."
        elif provider == "simulation":
            attempt.status = CallAttempt.SIMULATED
            attempt.provider_reference = f"simulated-{attempt.id}"
            attempt.provider_response = {"simulation": True, "real_call_placed": False}
            attempt.error = "SIMULATION ONLY — no telephone call was placed."
        elif provider == "twilio":
            try:
                _twilio_call(attempt)
            except ValueError as exc:
                attempt.status = CallAttempt.FAILED
                attempt.error = str(exc)
        else:
            attempt.status = CallAttempt.FAILED
            attempt.error = f"Unsupported telephony provider: {provider}"

        attempt.save()
        _save_audit(attempt)
        return attempt


def dispatch_escalation(event_id):
    """Dispatch each escalation event once; database uniqueness prevents duplicates."""
    event = AuditLog.objects.select_related("alert").filter(id=event_id).first()
    if not event or not event.alert:
        return []
    provider = getattr(settings, "TELEPHONY_PROVIDER", "disabled").lower()
    level = event.details.get("technician_level", event.alert.current_level)
    recipients = list(
        get_user_model()
        .objects.filter(
            is_active=True,
            profile__role=UserProfile.TECHNICIAN,
            profile__technician_level=level,
        )
        .select_related("profile")
        .order_by("id")
    )
    if not recipients:
        return [_dispatch_to_recipient(event, None, provider)]
    return [_dispatch_to_recipient(event, recipient, provider) for recipient in recipients]
