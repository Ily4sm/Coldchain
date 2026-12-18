import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import (
    Alert,
    AuditLog,
    CallAttempt,
    Dht11,
    MonitoringState,
    RefrigeratorConfig,
    TemperatureExposure,
    UserProfile,
)
from .services import record_measurement
from .telephony import dispatch_escalation

PASSWORD = "Strong-Lab-Password-2026!"
DEVICE_HEADERS = {"HTTP_X_DEVICE_KEY": "test-device-key"}


@override_settings(
    DEVICE_API_KEY="test-device-key",
    TELEPHONY_PROVIDER="simulation",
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

    def create_user(self, username, role=UserProfile.TECHNICIAN, level=3, phone="+212612345678", active=True):
        user = get_user_model().objects.create_user(
            username=username, email=f"{username}@example.com", password=PASSWORD, is_active=active
        )
        profile = user.profile
        profile.role = role
        profile.technician_level = level if role == UserProfile.TECHNICIAN else None
        profile.phone_number = phone if role == UserProfile.TECHNICIAN else ""
        profile.save()
        return user

    def create_technicians(self):
        self.tech3 = self.create_user("tech3", level=3, phone="+212612345603")
        self.tech2 = self.create_user("tech2", level=2, phone="+212612345602")
        self.tech1 = self.create_user("tech1", level=1, phone="+212612345601")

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

    def test_user_management_is_admin_only_and_validates_phone(self):
        technician = self.create_user("tech", level=3)
        self.login(technician)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.login()
        invalid = self.client.post(
            "/api/users/",
            data=json.dumps({"username": "new", "password": PASSWORD, "role": "technician", "technician_level": 2, "phone_number": "0612"}),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 400)
        valid = self.client.post(
            "/api/users/",
            data=json.dumps({"username": "new", "password": PASSWORD, "role": "technician", "technician_level": 2, "phone_number": "+212612345678"}),
            content_type="application/json",
        )
        self.assertEqual(valid.status_code, 201, valid.content)
        self.assertEqual(valid.json()["technician_level"], 2)
        self.assertTrue(AuditLog.objects.filter(event_type=AuditLog.USER_CREATED).exists())

    def test_admin_can_update_role_phone_and_active_state(self):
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
        self.assertEqual(user.profile.phone_number, "")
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
        self.assertEqual(CallAttempt.objects.count(), 0)

        self.abnormal()  # T=4
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.ACTIVE)
        self.assertEqual(alert.current_level, 3)
        self.assertEqual(CallAttempt.objects.count(), 1)
        self.assertEqual(CallAttempt.objects.get().technician_level, 3)

        self.abnormal(2)  # T=5,6
        self.assertEqual(CallAttempt.objects.count(), 1)
        self.abnormal()  # T=7
        alert.refresh_from_db()
        self.assertEqual(alert.current_level, 2)
        self.assertEqual(CallAttempt.objects.count(), 2)
        self.assertEqual(CallAttempt.objects.latest("id").technician_level, 2)

        self.abnormal(3)  # T=10
        alert.refresh_from_db()
        self.assertEqual(alert.current_level, 1)
        self.assertEqual(alert.counter, 10)
        self.assertEqual(CallAttempt.objects.count(), 3)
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
        self.assertEqual(CallAttempt.objects.count(), 4)
        self.assertEqual(CallAttempt.objects.latest("id").technician_level, 1)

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


class TelephonyTests(ColdChainTestCase):
    def test_simulation_is_explicit_and_never_marked_real(self):
        self.create_user("tech3", level=3)
        for _ in range(4):
            record_measurement(12, 45)
        attempt = CallAttempt.objects.get()
        self.assertEqual(attempt.status, CallAttempt.SIMULATED)
        self.assertFalse(attempt.provider_response["real_call_placed"])
        self.assertIn("SIMULATION UNIQUEMENT", attempt.error)

    def test_no_recipient_and_missing_phone_are_logged_as_failures(self):
        for _ in range(4):
            record_measurement(12, 45)
        attempt = CallAttempt.objects.get()
        self.assertEqual(attempt.status, CallAttempt.FAILED)
        self.assertIn("Aucun technicien actif", attempt.error)

    @override_settings(TELEPHONY_PROVIDER="disabled")
    def test_disabled_provider_is_not_a_call_success(self):
        self.create_user("tech3", level=3)
        for _ in range(4):
            record_measurement(12, 45)
        self.assertEqual(CallAttempt.objects.get().status, CallAttempt.DISABLED)

    @override_settings(TELEPHONY_PROVIDER="twilio")
    def test_missing_twilio_credentials_fails_without_network_request(self):
        self.create_user("tech3", level=3)
        for _ in range(4):
            record_measurement(12, 45)
        attempt = CallAttempt.objects.get()
        self.assertEqual(attempt.status, CallAttempt.FAILED)
        self.assertIn("identifiants", attempt.error)

    def test_dispatching_same_escalation_again_does_not_duplicate_calls(self):
        self.create_user("tech3", level=3)
        for _ in range(4):
            record_measurement(12, 45)
        event = AuditLog.objects.get(event_type=AuditLog.ALERT_CREATED)
        dispatch_escalation(event.id)
        self.assertEqual(CallAttempt.objects.filter(escalation_event=event).count(), 1)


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
            self.assertContains(response, "Cold Chain")
        self.assertEqual(self.client.get("/login/").status_code, 302)

    def test_logout_is_post_and_requires_new_login(self):
        self.login()
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        response = self.client.post("/logout/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)
