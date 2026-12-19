import io
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from pywebpush import WebPushException

from .models import (
    Alert,
    AuditLog,
    Dht11,
    MonitoringState,
    PushAttempt,
    PushSubscription,
    RefrigeratorConfig,
    TemperatureExposure,
    UserProfile,
)
from .push import dispatch_escalation
from .services import record_measurement

PASSWORD = "Strong-Lab-Password-2026!"
DEVICE_HEADERS = {"HTTP_X_DEVICE_KEY": "test-device-key"}


@override_settings(
    DEVICE_API_KEY="test-device-key",
    ALERTS_PROVIDER="simulation",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class ColdChainTestCase(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin", email="admin@example.com", password=PASSWORD
        )
        self.config = RefrigeratorConfig.load()

    def login(self, user=None):
        self.client.force_login(user or self.admin)

    def create_user(
        self, username, role=UserProfile.TECHNICIAN, level=3, active=True,
    ):
        user = get_user_model().objects.create_user(
            username=username, email=f"{username}@example.com", password=PASSWORD, is_active=active
        )
        profile = user.profile
        profile.role = role
        profile.technician_level = level if role == UserProfile.TECHNICIAN else None
        profile.save()
        return user

    def create_subscription(self, user, suffix, active=True):
        return PushSubscription.objects.create(
            user=user,
            endpoint=f"https://push.example.test/send/{suffix}",
            p256dh="B" * 87,
            auth="A" * 22,
            is_active=active,
        )

    def create_technicians(self):
        self.tech3 = self.create_user("tech3", level=3)
        self.tech2 = self.create_user("tech2", level=2)
        self.tech1 = self.create_user("tech1", level=1)
        self.sub3 = self.create_subscription(self.tech3, "tech3")
        self.sub2 = self.create_subscription(self.tech2, "tech2")
        self.sub1 = self.create_subscription(self.tech1, "tech1")

    def post_reading(self, temperature=5, humidity=45, reading_id=None, key="test-device-key"):
        payload = {"temperature": temperature, "humidity": humidity}
        if reading_id:
            payload["reading_id"] = reading_id
        headers = {"HTTP_X_DEVICE_KEY": key} if key is not None else {}
        return self.client.post(
            "/post/", data=json.dumps(payload), content_type="application/json", **headers
        )


class OriginalAPIAndDeviceTests(ColdChainTestCase):
    def test_original_list_requires_authentication_and_preserves_contract(self):
        Dht11.objects.create(temperature=5, humidity=45)
        self.assertEqual(self.client.get("/list/").status_code, 401)
        self.login()
        response = self.client.get("/list/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("data", response.json())
        self.assertEqual(len(response.json()["data"]), 1)
        self.assertEqual(response.json()["data"][0]["temperature"], 5)
        self.assertEqual(response.json()["data"][0]["status"], "normal")

    def test_device_key_is_required(self):
        self.assertEqual(self.post_reading(key=None).status_code, 401)
        self.assertEqual(self.post_reading(key="wrong").status_code, 401)
        self.assertEqual(Dht11.objects.count(), 0)

    def test_valid_post_records_backend_anomaly_data(self):
        response = self.post_reading(temperature=12, humidity=70, reading_id="reading-1")
        self.assertEqual(response.status_code, 201)
        measurement = Dht11.objects.get()
        self.assertEqual(measurement.status, Dht11.MULTIPLE)
        self.assertEqual(
            set(measurement.anomalies), {"temperature_too_high", "humidity_too_high"}
        )
        self.assertEqual(response.json()["measurement_interval_seconds"], 60)

    def test_invalid_payloads_are_rejected(self):
        for payload in (
            {"temperature": "not-a-number", "humidity": 40},
            {"temperature": 5, "humidity": 101},
            {"temperature": 5},
        ):
            response = self.client.post(
                "/post/", data=json.dumps(payload), content_type="application/json", **DEVICE_HEADERS
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(Dht11.objects.count(), 0)

    def test_duplicate_reading_id_is_idempotent_including_counter(self):
        first = self.post_reading(temperature=12, humidity=45, reading_id="same-reading")
        second = self.post_reading(temperature=12, humidity=45, reading_id="same-reading")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["duplicate"])
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertEqual(MonitoringState.load().counter, 1)
        self.assertEqual(Alert.objects.count(), 1)

    def test_device_configuration_uses_saved_interval(self):
        self.config.measurement_interval_minutes = 15
        self.config.save()
        response = self.client.get("/device/config/", **DEVICE_HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["measurement_interval_seconds"], 900)
        self.assertEqual(self.client.get("/device/config/").status_code, 401)


class AuthenticationAndPermissionTests(ColdChainTestCase):
    def test_login_with_username_and_email_and_logout(self):
        for identifier in ("admin", "admin@example.com"):
            response = self.client.post(
                "/login/", {"username": identifier, "password": PASSWORD}, follow=True
            )
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["user"].is_authenticated)
            self.client.post("/logout/")
        response = self.client.post("/login/", {"username": "admin", "password": "bad"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["user"].is_authenticated)

    def test_inactive_user_cannot_login(self):
        viewer = self.create_user("inactive", role=UserProfile.VIEWER, active=False)
        response = self.client.post("/login/", {"username": viewer.username, "password": PASSWORD})
        self.assertFalse(response.context["user"].is_authenticated)

    def test_only_admin_can_change_configuration(self):
        technician = self.create_user("tech", level=3)
        self.login(technician)
        self.assertEqual(self.client.get("/api/configuration/").status_code, 200)
        response = self.client.patch(
            "/api/configuration/", data=json.dumps({"max_temperature": 9}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)
        self.login()
        response = self.client.patch(
            "/api/configuration/", data=json.dumps({"max_temperature": 9}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RefrigeratorConfig.load().max_temperature, 9)
        self.assertTrue(AuditLog.objects.filter(event_type=AuditLog.CONFIG_UPDATED, actor=self.admin).exists())

    def test_configuration_cross_field_validation(self):
        self.login()
        response = self.client.patch(
            "/api/configuration/",
            data=json.dumps({"min_temperature": 10, "max_temperature": 8}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(RefrigeratorConfig.load().min_temperature, 2)

    def test_user_management_is_admin_only_and_validates_level(self):
        technician = self.create_user("tech", level=3)
        self.login(technician)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.login()
        invalid = self.client.post(
            "/api/users/",
            data=json.dumps({"username": "new", "password": PASSWORD, "role": "technician", "technician_level": 5}),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 400)
        valid = self.client.post(
            "/api/users/",
            data=json.dumps({
                "username": "new", "password": PASSWORD, "role": "technician",
                "technician_level": 2,
            }),
            content_type="application/json",
        )
        self.assertEqual(valid.status_code, 201, valid.content)
        self.assertEqual(valid.json()["technician_level"], 2)
        self.assertEqual(valid.json()["push_subscriptions_count"], 0)
        self.assertTrue(AuditLog.objects.filter(event_type=AuditLog.USER_CREATED).exists())

    def test_admin_sees_active_push_subscription_count_per_user(self):
        user = self.create_user("subscribed", level=3)
        self.create_subscription(user, "user-a")
        self.create_subscription(user, "user-b", active=False)
        self.login()
        listed = self.client.get("/api/users/").json()["data"]
        row = next(item for item in listed if item["id"] == user.id)
        self.assertEqual(row["push_subscriptions_count"], 1)
        self.assertNotIn("phone_number", row)
        self.assertNotIn("telegram_chat_id", row)

    def test_admin_can_update_role_and_active_state(self):
        user = self.create_user("editable", level=2)
        self.login()
        response = self.client.patch(
            f"/api/users/{user.id}/",
            data=json.dumps({"role": "viewer", "is_active": False}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(user.profile.role, UserProfile.VIEWER)
        self.assertIsNone(user.profile.technician_level)
        self.assertEqual(response.json()["role"], UserProfile.VIEWER)
        self.assertTrue(AuditLog.objects.filter(event_type=AuditLog.USER_UPDATED).exists())

    def test_admin_pages_and_api_are_backend_protected(self):
        technician = self.create_user("tech", level=3)
        self.login(technician)
        for url in ("/configuration/", "/users/", "/audit/", "/api/audit/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.login()
        for url in ("/configuration/", "/users/", "/audit/", "/api/audit/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class CounterAndAlertTests(ColdChainTestCase):
    def setUp(self):
        super().setUp()
        self.create_technicians()

    def abnormal(self, count=1):
        for _ in range(count):
            record_measurement(12, 45)

    def test_scenario_a_normal_measurements_keep_counter_zero(self):
        record_measurement(5, 45)
        record_measurement(5, 45)
        self.assertEqual(MonitoringState.load().counter, 0)
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(Dht11.objects.last().status, Dht11.NORMAL)

    def test_scenarios_b_c_d_e_exact_escalation_thresholds_and_no_repeats(self):
        self.abnormal(3)
        alert = Alert.objects.get()
        self.assertEqual(MonitoringState.load().counter, 3)
        self.assertEqual(alert.status, Alert.MONITORING)
        self.assertEqual(PushAttempt.objects.count(), 0)

        self.abnormal()  # T=4
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.ACTIVE)
        self.assertEqual(alert.current_level, 3)
        self.assertEqual(PushAttempt.objects.count(), 1)
        self.assertEqual(PushAttempt.objects.get().technician_level, 3)

        self.abnormal(2)  # T=5,6
        self.assertEqual(PushAttempt.objects.count(), 1)
        self.abnormal()  # T=7
        alert.refresh_from_db()
        self.assertEqual(alert.current_level, 2)
        self.assertEqual(PushAttempt.objects.count(), 2)
        self.assertEqual(PushAttempt.objects.latest("id").technician_level, 2)

        self.abnormal(3)  # T=10
        alert.refresh_from_db()
        self.assertEqual(alert.current_level, 1)
        self.assertEqual(alert.counter, 10)
        self.assertEqual(PushAttempt.objects.count(), 3)
        thresholds = list(
            AuditLog.objects.filter(event_type__in=[AuditLog.ALERT_CREATED, AuditLog.ALERT_ESCALATED])
            .order_by("created_at", "id").values_list("details__counter", flat=True)
        )
        self.assertEqual(thresholds, [4, 7, 10])

    def test_level_one_repeats_every_three_ignored_abnormal_readings(self):
        self.abnormal(13)
        alert = Alert.objects.get()
        self.assertEqual(alert.current_level, 1)
        self.assertEqual(alert.next_escalation_counter, 16)
        self.assertEqual(PushAttempt.objects.count(), 4)
        self.assertEqual(PushAttempt.objects.latest("id").technician_level, 1)

    def test_scenario_f_normal_reading_resolves_cycle_and_preserves_history(self):
        self.abnormal(4)
        alert = Alert.objects.get()
        record_measurement(5, 45)
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.RESOLVED)
        self.assertIsNotNone(alert.resolved_at)
        self.assertEqual(alert.counter, 4)
        self.assertEqual(MonitoringState.load().counter, 0)
        self.assertIsNone(MonitoringState.load().current_alert)
        self.assertTrue(alert.logs.filter(event_type=AuditLog.ALERT_RESOLVED).exists())
        self.assertEqual(Dht11.objects.count(), 5)

    def test_scenario_g_authorized_technician_stop_resets_and_audits(self):
        self.abnormal(4)
        alert = Alert.objects.get()
        self.login(self.tech3)
        response = self.client.post(
            f"/api/alerts/{alert.id}/stop/", data=json.dumps({"reason": "Door closed"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.STOPPED)
        self.assertEqual(alert.stopped_by, self.tech3)
        self.assertEqual(alert.previous_alert_level, 3)
        self.assertEqual(MonitoringState.load().counter, 0)
        event = alert.logs.get(event_type=AuditLog.ALERT_STOPPED)
        self.assertEqual(event.actor, self.tech3)
        self.assertEqual(event.details["previous_alert_level"], 3)
        self.assertIsNotNone(MonitoringState.load().current_exposure)

    def test_scenario_h_unauthorized_user_cannot_stop(self):
        self.abnormal(4)
        alert = Alert.objects.get()
        viewer = self.create_user("viewer", role=UserProfile.VIEWER)
        self.login(viewer)
        response = self.client.post(f"/api/alerts/{alert.id}/stop/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 403)
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.ACTIVE)

    def test_scenario_i_new_anomaly_after_stop_starts_new_cycle(self):
        self.abnormal(4)
        old_alert = Alert.objects.get()
        self.login(self.tech1)
        self.client.post(f"/api/alerts/{old_alert.id}/stop/", data="{}", content_type="application/json")
        self.abnormal()
        self.assertEqual(MonitoringState.load().counter, 1)
        self.assertEqual(Alert.objects.count(), 2)
        new_alert = Alert.objects.latest("id")
        self.assertNotEqual(old_alert.id, new_alert.id)
        self.assertEqual(new_alert.status, Alert.MONITORING)
        self.assertEqual(new_alert.counter, 1)

    def test_stopping_twice_is_rejected(self):
        self.abnormal(4)
        alert = Alert.objects.get()
        self.login(self.tech1)
        self.client.post(f"/api/alerts/{alert.id}/stop/", data="{}", content_type="application/json")
        response = self.client.post(f"/api/alerts/{alert.id}/stop/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_temperature_and_humidity_classification(self):
        cases = [
            (1, 45, Dht11.TEMPERATURE, ["temperature_too_low"]),
            (9, 45, Dht11.TEMPERATURE, ["temperature_too_high"]),
            (5, 20, Dht11.HUMIDITY, ["humidity_too_low"]),
            (5, 70, Dht11.HUMIDITY, ["humidity_too_high"]),
            (9, 70, Dht11.MULTIPLE, ["temperature_too_high", "humidity_too_high"]),
        ]
        for temperature, humidity, expected_status, expected_anomalies in cases:
            record_measurement(temperature, humidity)
            measurement = Dht11.objects.latest("id")
            self.assertEqual(measurement.status, expected_status)
            self.assertEqual(measurement.anomalies, expected_anomalies)
            record_measurement(5, 45)


class TemperatureExposureTests(ColdChainTestCase):
    def setUp(self):
        super().setUp()
        self.start = timezone.now() - timedelta(days=2)

    def test_normal_temperature_before_ten_hours_ends_and_resets_episode(self):
        record_measurement(12, 45, recorded_at=self.start)
        exposure = TemperatureExposure.objects.get()
        record_measurement(5, 45, recorded_at=self.start + timedelta(hours=1))
        exposure.refresh_from_db()
        self.assertIsNotNone(exposure.ended_at)
        self.assertEqual(exposure.duration_seconds, 3600)
        self.assertIsNone(exposure.critical_at)
        self.assertIsNone(MonitoringState.load().current_exposure)
        record_measurement(1, 45, recorded_at=self.start + timedelta(hours=2))
        self.assertEqual(TemperatureExposure.objects.count(), 2)

    def test_humidity_anomaly_does_not_start_or_preserve_temperature_exposure(self):
        record_measurement(5, 80, recorded_at=self.start)
        self.assertEqual(TemperatureExposure.objects.count(), 0)
        record_measurement(12, 45, recorded_at=self.start + timedelta(minutes=1))
        exposure = TemperatureExposure.objects.get()
        record_measurement(5, 80, recorded_at=self.start + timedelta(minutes=2))
        exposure.refresh_from_db()
        self.assertIsNotNone(exposure.ended_at)

    def test_exactly_ten_hours_is_not_critical_but_more_than_ten_hours_is(self):
        record_measurement(12, 45, recorded_at=self.start)
        record_measurement(12, 45, recorded_at=self.start + timedelta(hours=10))
        exposure = TemperatureExposure.objects.get()
        self.assertIsNone(exposure.critical_at)
        record_measurement(12, 45, recorded_at=self.start + timedelta(hours=10, seconds=1))
        exposure.refresh_from_db()
        self.assertIsNotNone(exposure.critical_at)
        self.assertEqual(
            AuditLog.objects.filter(event_type=AuditLog.PRODUCT_DISCARD, exposure=exposure).count(), 1
        )
        record_measurement(12, 45, recorded_at=self.start + timedelta(hours=12))
        self.assertEqual(
            AuditLog.objects.filter(event_type=AuditLog.PRODUCT_DISCARD, exposure=exposure).count(), 1
        )
        event = AuditLog.objects.get(event_type=AuditLog.PRODUCT_DISCARD)
        self.assertEqual(event.details["message"], "PRODUCT MUST BE DISCARDED")
        self.assertIn("température à cœur du produit", event.details["basis"])

    def test_missing_measurements_flag_gap_without_resetting_as_safe(self):
        record_measurement(12, 45, recorded_at=self.start)
        record_measurement(12, 45, recorded_at=self.start + timedelta(hours=2))
        exposure = TemperatureExposure.objects.get()
        self.assertTrue(exposure.has_data_gap)
        self.assertGreater(exposure.gap_seconds, 0)
        self.assertEqual(TemperatureExposure.objects.count(), 1)
        self.assertTrue(AuditLog.objects.filter(event_type=AuditLog.EXPOSURE_DATA_GAP).exists())
        self.assertIsNotNone(MonitoringState.load().current_exposure)

    def test_critical_warning_survives_temperature_recovery_and_new_queries(self):
        record_measurement(12, 45, recorded_at=self.start)
        record_measurement(12, 45, recorded_at=self.start + timedelta(hours=11))
        record_measurement(5, 45, recorded_at=self.start + timedelta(hours=11, minutes=5))
        self.login()
        response = self.client.get("/api/dashboard/")
        self.assertEqual(response.json()["critical_event"]["message"], "PRODUCT MUST BE DISCARDED")
        self.assertIsNone(response.json()["temperature_exposure"])


class PushDispatchTests(ColdChainTestCase):
    def trigger(self):
        for _ in range(4):
            record_measurement(12, 45)

    def test_simulation_is_explicit_and_never_marks_real_push(self):
        user = self.create_user("tech3", level=3)
        self.create_subscription(user, "sim")
        self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.SIMULATED)
        self.assertFalse(attempt.provider_response["real_push_sent"])
        self.assertIn("SIMULATION UNIQUEMENT", attempt.error)
        self.assertEqual(attempt.provider, "webpush")
        self.assertEqual(attempt.recipient, user)
        self.assertEqual(attempt.technician_level, 3)
        self.assertEqual(attempt.endpoint, "push.example.test/…nd/sim")
        audit = AuditLog.objects.get(event_type=AuditLog.PUSH_ATTEMPT)
        self.assertEqual(audit.alert, attempt.alert)
        self.assertEqual(audit.details["push_attempt_id"], attempt.id)
        self.assertEqual(audit.details["status"], PushAttempt.SIMULATED)

    def test_no_subscribed_device_stays_silent(self):
        self.create_user("tech3", level=3)
        self.trigger()
        self.assertEqual(PushAttempt.objects.count(), 0)
        self.assertFalse(AuditLog.objects.filter(event_type=AuditLog.PUSH_ATTEMPT).exists())

    @override_settings(ALERTS_PROVIDER="disabled")
    def test_disabled_provider_records_disabled_status(self):
        user = self.create_user("tech3", level=3)
        self.create_subscription(user, "disabled")
        self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.DISABLED)
        self.assertIn("désactivées", attempt.error)
        self.assertEqual(
            AuditLog.objects.get(event_type=AuditLog.PUSH_ATTEMPT).details["status"],
            PushAttempt.DISABLED,
        )

    @override_settings(
        ALERTS_PROVIDER="webpush", WEBPUSH_VAPID_PUBLIC_KEY="", WEBPUSH_VAPID_PRIVATE_KEY=""
    )
    def test_missing_vapid_keys_fails_without_network_request(self):
        user = self.create_user("tech3", level=3)
        self.create_subscription(user, "missing-keys")
        with mock.patch("DHT.push.webpush") as mocked:
            self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.FAILED)
        self.assertIn("clés VAPID", attempt.error)
        mocked.assert_not_called()

    def test_dispatching_same_escalation_again_does_not_duplicate(self):
        user = self.create_user("tech3", level=3)
        self.create_subscription(user, "duplicate")
        self.trigger()
        event = AuditLog.objects.get(event_type=AuditLog.ALERT_CREATED)
        dispatch_escalation(event.id)
        self.assertEqual(PushAttempt.objects.filter(escalation_event=event).count(), 1)
        self.assertEqual(AuditLog.objects.filter(event_type=AuditLog.PUSH_ATTEMPT).count(), 1)

    def test_all_active_devices_at_level_receive_and_other_levels_are_ignored(self):
        user = self.create_user("tech3", level=3)
        first = self.create_subscription(user, "device-one")
        second = self.create_subscription(user, "device-two")
        other = self.create_user("tech2", level=2)
        other_sub = self.create_subscription(other, "other-level")
        inactive = self.create_user("inactive", level=3, active=False)
        inactive_sub = self.create_subscription(inactive, "inactive-device")
        self.trigger()
        attempts = list(PushAttempt.objects.order_by("id"))
        self.assertEqual(len(attempts), 2)
        self.assertEqual({attempt.subscription_id for attempt in attempts}, {first.id, second.id})
        self.assertNotIn(other_sub.id, {attempt.subscription_id for attempt in attempts})
        self.assertNotIn(inactive_sub.id, {attempt.subscription_id for attempt in attempts})
        self.assertEqual({attempt.technician_level for attempt in attempts}, {3})


@override_settings(
    ALERTS_PROVIDER="webpush",
    WEBPUSH_VAPID_PUBLIC_KEY="test-public-key",
    WEBPUSH_VAPID_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\ntest\n-----END PRIVATE KEY-----",
    WEBPUSH_VAPID_SUBJECT="mailto:alerts@example.test",
)
class PushWebPushTests(ColdChainTestCase):
    def trigger(self):
        for _ in range(4):
            record_measurement(12, 45)

    def test_alert_sends_push_once_and_audits_without_leaking_endpoint(self):
        user = self.create_user("tech3", level=3)
        subscription = self.create_subscription(user, "device-success")
        with mock.patch(
            "DHT.push.webpush", return_value=SimpleNamespace(status_code=201)
        ) as mocked:
            self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.SENT)
        self.assertEqual(attempt.provider, "webpush")
        self.assertEqual(attempt.provider_response, {"http_status": 201, "accepted": True})
        self.assertIn("ne sont pas confirmés", attempt.error)
        self.assertEqual(attempt.subscription, subscription)
        self.assertEqual(attempt.recipient, user)
        self.assertEqual(attempt.technician_level, 3)
        self.assertTrue(attempt.endpoint.startswith("push.example.test/"))
        self.assertNotIn("/send/device-success", attempt.endpoint)

        mocked.assert_called_once()
        kwargs = mocked.call_args.kwargs
        self.assertEqual(kwargs["subscription_info"]["endpoint"], subscription.endpoint)
        self.assertEqual(kwargs["subscription_info"]["keys"], {"p256dh": subscription.p256dh, "auth": subscription.auth})
        self.assertTrue(kwargs["vapid_private_key"].startswith("-----BEGIN PRIVATE KEY-----"))
        self.assertEqual(kwargs["vapid_claims"], {"sub": "mailto:alerts@example.test"})
        self.assertEqual(kwargs["timeout"], 10)
        self.assertEqual(kwargs["headers"], {"Urgency": "high"})
        payload = json.loads(kwargs["data"])
        self.assertEqual(payload["alert_id"], attempt.alert_id)
        self.assertEqual(payload["level"], 3)
        self.assertEqual(payload["tag"], f"coldchain-alert-{attempt.alert_id}")
        self.assertIn("ColdChain", payload["title"])
        self.assertEqual(payload["url"], f"/alerts/?alert={attempt.alert_id}")

        audit = AuditLog.objects.get(event_type=AuditLog.PUSH_ATTEMPT)
        self.assertEqual(audit.alert, attempt.alert)
        self.assertEqual(audit.details["status"], PushAttempt.SENT)
        self.assertEqual(audit.details["recipient"], "tech3")
        self.assertNotIn(subscription.endpoint, json.dumps(audit.details))

        self.login()
        alerts = self.client.get("/api/alerts/").json()["data"]
        alert = next(item for item in alerts if item["id"] == attempt.alert_id)
        serialized = alert["push_attempts"][0]
        self.assertEqual(serialized["status"], PushAttempt.SENT)
        self.assertEqual(serialized["endpoint"], attempt.endpoint)
        self.assertNotIn(subscription.endpoint, json.dumps(alert))
        self.assertNotIn("call_attempts", alert)
        self.assertNotIn("telegram_attempts", alert)
        self.assertNotIn("p256dh", json.dumps(serialized))
        self.assertNotIn("auth", json.dumps(serialized))

    def test_webpush_exception_is_failure_without_retry_or_endpoint_leak(self):
        user = self.create_user("tech3", level=3)
        subscription = self.create_subscription(user, "device-gone")
        error = WebPushException("Push failed", response=SimpleNamespace(status_code=410))
        with mock.patch("DHT.push.webpush", side_effect=error) as mocked:
            self.trigger()
            event = AuditLog.objects.get(event_type=AuditLog.ALERT_CREATED)
            dispatch_escalation(event.id)
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.FAILED)
        self.assertIn("HTTP 410", attempt.error)
        self.assertEqual(attempt.provider_response, {"http_status": 410})
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(AuditLog.objects.filter(event_type=AuditLog.PUSH_ATTEMPT).count(), 1)
        self.assertNotIn(subscription.endpoint, attempt.error)
        self.assertNotIn(subscription.endpoint, json.dumps(attempt.provider_response))

    def test_network_timeout_is_uncertain_failure_without_retry(self):
        user = self.create_user("tech3", level=3)
        self.create_subscription(user, "device-timeout")
        with mock.patch("DHT.push.webpush", side_effect=TimeoutError()) as mocked:
            self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.status, PushAttempt.FAILED)
        self.assertIn("aboutissement est incertain", attempt.error)
        self.assertIn("TimeoutError", attempt.error)
        self.assertEqual(attempt.provider_response, {"network_error": "TimeoutError"})
        self.assertEqual(mocked.call_count, 1)

    def test_only_active_technicians_at_level_receive_push(self):
        target = self.create_user("tech3", level=3)
        target_sub = self.create_subscription(target, "target")
        other = self.create_user("other-level", level=2)
        self.create_subscription(other, "other")
        inactive = self.create_user("inactive", level=3, active=False)
        self.create_subscription(inactive, "inactive")
        with mock.patch("DHT.push.webpush", return_value=SimpleNamespace(status_code=201)) as mocked:
            self.trigger()
        attempt = PushAttempt.objects.get()
        self.assertEqual(attempt.recipient, target)
        self.assertEqual(attempt.subscription, target_sub)
        self.assertEqual(mocked.call_count, 1)


class PushSubscriptionAPITests(ColdChainTestCase):
    def payload(self, endpoint="https://push.example.test/send/api", p256dh="B" * 87, auth="A" * 22):
        return {"endpoint": endpoint, "p256dh": p256dh, "auth": auth}

    def test_push_endpoints_require_authentication(self):
        self.assertEqual(self.client.get("/api/push/status/").status_code, 401)
        for url in ("/api/push/subscribe/", "/api/push/unsubscribe/", "/api/push/test/"):
            response = self.client.post(url, data="{}", content_type="application/json")
            self.assertEqual(response.status_code, 401, url)

    def test_subscribe_validates_input_and_is_idempotent(self):
        self.login()
        bad_url = self.client.post(
            "/api/push/subscribe/",
            data=json.dumps(self.payload("http://example.com/push")),
            content_type="application/json",
        )
        self.assertEqual(bad_url.status_code, 400)
        self.assertIn("endpoint", bad_url.json())
        bad_key = self.client.post(
            "/api/push/subscribe/",
            data=json.dumps(self.payload(p256dh="not valid!")),
            content_type="application/json",
        )
        self.assertEqual(bad_key.status_code, 400)
        self.assertIn("p256dh", bad_key.json())
        created = self.client.post(
            "/api/push/subscribe/", data=json.dumps(self.payload()), content_type="application/json"
        )
        self.assertEqual(created.status_code, 201, created.content)
        body = created.json()
        self.assertTrue(body["masked_endpoint"].startswith("push.example.test/"))
        self.assertNotIn("https://push.example.test/send/api", json.dumps(body))
        self.assertNotIn("p256dh", body)
        self.assertNotIn("auth", body)
        subscription = PushSubscription.objects.get()
        self.assertEqual(subscription.user, self.admin)
        self.assertEqual(subscription.p256dh, "B" * 87)

        updated = self.client.post(
            "/api/push/subscribe/",
            data=json.dumps(self.payload(p256dh="C" * 87)),
            content_type="application/json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 1)
        self.assertEqual(PushSubscription.objects.get().p256dh, "C" * 87)

        status_response = self.client.get("/api/push/status/")
        self.assertEqual(status_response.status_code, 200)
        status_data = status_response.json()
        self.assertEqual(status_data["mode"], "simulation")
        self.assertEqual(status_data["subscription_count"], 1)
        self.assertEqual(len(status_data["subscriptions"]), 1)
        serialized = json.dumps(status_data)
        self.assertNotIn("https://push.example.test/send/api", serialized)
        self.assertNotIn("p256dh", serialized)
        self.assertNotIn("auth", serialized)

    def test_unsubscribe_only_removes_current_users_subscription(self):
        self.login()
        endpoint = "https://push.example.test/send/owned"
        self.assertEqual(
            self.client.post(
                "/api/push/subscribe/", data=json.dumps(self.payload(endpoint)), content_type="application/json"
            ).status_code,
            201,
        )
        other = self.create_user("other", level=3)
        other_sub = self.create_subscription(other, "other")
        foreign = self.client.post(
            "/api/push/unsubscribe/",
            data=json.dumps({"endpoint": other_sub.endpoint}),
            content_type="application/json",
        )
        self.assertEqual(foreign.json()["deleted"], 0)
        self.assertTrue(PushSubscription.objects.filter(pk=other_sub.pk).exists())
        own = self.client.post(
            "/api/push/unsubscribe/",
            data=json.dumps({"endpoint": endpoint}),
            content_type="application/json",
        )
        self.assertEqual(own.json()["deleted"], 1)
        self.assertFalse(PushSubscription.objects.filter(endpoint=endpoint).exists())
        missing = self.client.post(
            "/api/push/unsubscribe/", data="{}", content_type="application/json"
        )
        self.assertEqual(missing.status_code, 400)

    def test_push_status_lists_active_alerts(self):
        self.login()
        for _ in range(4):
            record_measurement(12, 45)
        data = self.client.get("/api/push/status/").json()
        self.assertEqual(data["mode"], "simulation")
        self.assertEqual(len(data["active_alerts"]), 1)
        alert = data["active_alerts"][0]
        self.assertEqual(alert["current_level"], 3)
        self.assertEqual(alert["counter"], 4)
        self.assertEqual(alert["anomaly_type"], Dht11.TEMPERATURE)

    @override_settings(ALERTS_PROVIDER="simulation")
    def test_test_push_simulation_audits_without_network(self):
        self.login()
        no_device = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(no_device.status_code, 400)
        self.assertIn("Aucun appareil", no_device.json()["detail"])
        self.create_subscription(self.admin, "admin-device")
        with mock.patch("DHT.push.webpush") as mocked:
            response = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"sent": 0, "failed": 0, "simulated": 1, "subscriptions": 1})
        mocked.assert_not_called()
        audit = AuditLog.objects.get(event_type=AuditLog.PUSH_TEST)
        self.assertEqual(audit.actor, self.admin)
        self.assertEqual(audit.details["simulated"], 1)

    @override_settings(ALERTS_PROVIDER="disabled")
    def test_test_push_disabled_returns_400(self):
        self.login()
        self.create_subscription(self.admin, "admin-device")
        response = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("désactivées", response.json()["detail"])

    @override_settings(ALERTS_PROVIDER="twilio")
    def test_test_push_unknown_provider_returns_400_without_network(self):
        self.login()
        self.create_subscription(self.admin, "admin-device")
        with mock.patch("DHT.push.webpush") as mocked:
            response = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("non pris en charge", response.json()["detail"])
        mocked.assert_not_called()
        self.assertFalse(AuditLog.objects.filter(event_type=AuditLog.PUSH_TEST).exists())

    @override_settings(
        ALERTS_PROVIDER="webpush",
        WEBPUSH_VAPID_PUBLIC_KEY="",
        WEBPUSH_VAPID_PRIVATE_KEY="",
    )
    def test_test_push_webpush_missing_keys_returns_400_without_network(self):
        self.login()
        self.create_subscription(self.admin, "admin-device")
        with mock.patch("DHT.push.webpush") as mocked:
            response = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("clés VAPID", response.json()["detail"])
        mocked.assert_not_called()

    @override_settings(
        ALERTS_PROVIDER="webpush",
        WEBPUSH_VAPID_PUBLIC_KEY="pub",
        WEBPUSH_VAPID_PRIVATE_KEY="priv",
    )
    def test_test_push_webpush_counts_success_and_failure(self):
        self.login()
        self.create_subscription(self.admin, "device-ok")
        self.create_subscription(self.admin, "device-ko")
        with mock.patch(
            "DHT.push.webpush",
            side_effect=[SimpleNamespace(status_code=201), RuntimeError("offline")],
        ):
            response = self.client.post("/api/push/test/", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"sent": 1, "failed": 1, "simulated": 0, "subscriptions": 2})


class PWAAndVapidTests(ColdChainTestCase):
    def test_manifest_and_service_worker_are_local_and_public(self):
        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest["Content-Type"], "application/manifest+json")
        data = manifest.json()
        self.assertEqual(data["start_url"], "/")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual([icon["sizes"] for icon in data["icons"]], ["192x192", "512x512"])
        for icon in data["icons"]:
            self.assertTrue(icon["src"].startswith("/static/DHT/images/"))
            self.assertFalse(icon["src"].startswith("http"))
        service_worker = self.client.get("/service-worker.js")
        self.assertEqual(service_worker.status_code, 200)
        self.assertTrue(service_worker["Content-Type"].startswith("application/javascript"))
        self.assertEqual(service_worker["Service-Worker-Allowed"], "/")
        content = service_worker.content.decode()
        self.assertIn("showNotification", content)
        self.assertIn("notificationclick", content)
        self.assertNotIn("http://", content)
        self.assertNotIn("https://", content)

    def test_dashboard_api_exposes_push_instead_of_telephony(self):
        self.login()
        data = self.client.get("/api/dashboard/").json()
        self.assertIn("push", data)
        self.assertNotIn("telephony", data)
        self.assertEqual(data["push"]["mode"], "simulation")
        self.assertEqual(data["push"]["subscriptions"], 0)
        self.assertFalse(data["push"]["enabled"])

    def test_generate_vapid_keys_command_creates_private_key_and_prints_public_key(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "vapid.pem"
            output = io.StringIO()
            call_command("generate_vapid_keys", output=str(target), stdout=output)
            self.assertTrue(target.is_file())
            self.assertIn("BEGIN PRIVATE KEY", target.read_text(encoding="utf-8"))
            text = output.getvalue()
            self.assertIn("WEBPUSH_VAPID_PUBLIC_KEY", text)
            self.assertIn("WEBPUSH_VAPID_PRIVATE_KEY_FILE", text)
            self.assertIn("ALERTS_PROVIDER", text)


class HistoryDashboardAndFrontendTests(ColdChainTestCase):
    def test_dashboard_empty_state_has_no_fake_measurement(self):
        self.login()
        data = self.client.get("/api/dashboard/").json()
        self.assertIsNone(data["latest_measurement"])
        self.assertEqual(data["status"], "no_data")
        self.assertEqual(data["anomaly_counter"], 0)

    def test_history_filters_pagination_and_chart_order(self):
        base = timezone.now() - timedelta(days=1)
        for index in range(3):
            Dht11.objects.create(temperature=index + 4, humidity=45, date=base + timedelta(hours=index))
        self.login()
        response = self.client.get(
            "/api/history/", {"start": (base + timedelta(minutes=30)).isoformat(), "page_size": 1, "page": 1}
        )
        data = response.json()
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["num_pages"], 2)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["chart_data"][0]["temperature"], 5)
        self.assertEqual(data["chart_data"][1]["temperature"], 6)

    def test_csv_period_filter_headers_bom_and_authentication(self):
        now = timezone.now()
        Dht11.objects.create(temperature=5, humidity=45, date=now - timedelta(days=10))
        Dht11.objects.create(temperature=6, humidity=46, date=now - timedelta(days=40))
        Dht11.objects.create(temperature=7, humidity=47, date=now - timedelta(days=400))
        self.assertEqual(self.client.get("/export/csv/?period=1").status_code, 401)
        self.login()
        one_month = self.client.get("/export/csv/?period=1")
        content = one_month.content.decode("utf-8-sig")
        self.assertEqual(one_month.status_code, 200)
        self.assertEqual(one_month["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("Horodatage (UTC)", content)
        self.assertEqual(len(content.strip().splitlines()), 2)
        three_months = self.client.get("/export/csv/?period=3").content.decode("utf-8-sig")
        self.assertEqual(len(three_months.strip().splitlines()), 3)
        csv_accept = self.client.get("/export/csv/?period=3", HTTP_ACCEPT="text/csv")
        self.assertEqual(csv_accept.status_code, 200)
        self.assertEqual(csv_accept["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(self.client.get("/export/csv/?period=2").status_code, 400)

    def test_all_frontend_pages_load_for_admin(self):
        self.login()
        for url in ("/", "/alerts/", "/history/", "/configuration/", "/users/", "/audit/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertContains(response, "ColdChain")
        self.assertEqual(self.client.get("/login/").status_code, 302)

    def test_logout_is_post_and_requires_new_login(self):
        self.login()
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        response = self.client.post("/logout/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)

