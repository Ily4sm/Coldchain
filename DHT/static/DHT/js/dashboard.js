(function () {
    "use strict";
    const $ = id => document.getElementById(id);
    let loading = false;
    let exposureTicker = null;

    function text(id, value) { $(id).textContent = value; }
    function hasAnomaly(measurement, parameter) {
        return Boolean(measurement && measurement.anomalies.some(code => code.startsWith(parameter)));
    }

    function renderExposure(exposure) {
        if (exposureTicker) window.clearInterval(exposureTicker);
        if (!exposure) {
            text("exposure-duration", "0h 00m");
            text("exposure-details", "No active abnormal-temperature episode.");
            return;
        }
        const fetchedAt = Date.now();
        const update = () => {
            const elapsed = Math.floor((Date.now() - fetchedAt) / 1000);
            text("exposure-duration", App.duration(exposure.duration_seconds + elapsed));
        };
        update();
        exposureTicker = window.setInterval(update, 1000);
        const gapWarning = exposure.has_data_gap ? " Measurement gaps make continuity uncertain; this episode was not treated as safe." : "";
        text("exposure-details", `Continuous abnormal-temperature tracking since ${App.formatDate(exposure.started_at)}.${gapWarning}`);
    }

    function render(data) {
        const measurement = data.latest_measurement;
        const config = data.configuration;
        text("dashboard-subtitle", `${data.refrigerator} · Live data from Django`);
        text("temperature-range", `Acceptable range: ${config.min_temperature}–${config.max_temperature} °C`);
        text("humidity-range", `Acceptable range: ${config.min_humidity}–${config.max_humidity} % RH`);
        text("config-temperature", `${config.min_temperature} °C to ${config.max_temperature} °C`);
        text("config-humidity", `${config.min_humidity}% to ${config.max_humidity}% RH`);
        text("config-interval", `Every ${config.measurement_interval_minutes} minute${config.measurement_interval_minutes === 1 ? "" : "s"}`);
        text("config-updated", App.formatDate(config.updated_at));
        text("active-alerts", data.active_alert_count);
        text("counter", data.anomaly_counter);
        text("last-measurement", App.timeAgo(data.seconds_since_measurement));
        $("stale-banner").hidden = !data.measurement_stale;
        $("sensor-state").className = `status-badge ${data.measurement_stale ? "warning" : "normal"}`;
        text("sensor-state", data.measurement_stale ? "Data stale / missing" : "Measurements up to date");

        if (measurement) {
            text("temperature", Number(measurement.temperature).toFixed(1));
            text("humidity", Number(measurement.humidity).toFixed(1));
            const tempAbnormal = hasAnomaly(measurement, "temperature");
            const humidityAbnormal = hasAnomaly(measurement, "humidity");
            $("temperature-state").className = `status-badge ${tempAbnormal ? "danger" : "normal"}`;
            text("temperature-state", tempAbnormal ? "Outside range" : "Within range");
            $("humidity-state").className = `status-badge ${humidityAbnormal ? "danger" : "normal"}`;
            text("humidity-state", humidityAbnormal ? "Outside range" : "Within range");
            text("current-status", App.statusLabels[measurement.status] || measurement.status);
            $("status-card").classList.toggle("accent-green", measurement.status === "normal");
            $("latest-details").innerHTML = `<dl>
                <div><dt>Recorded at</dt><dd>${App.escapeHtml(App.formatDate(measurement.date))}</dd></div>
                <div><dt>Refrigerator</dt><dd>${App.escapeHtml(measurement.refrigerator)}</dd></div>
                <div><dt>Measurement status</dt><dd>${App.badge(measurement.status)}</dd></div>
                <div><dt>Anomaly information</dt><dd>${App.anomalies(measurement.anomalies)}</dd></div>
            </dl>`;
        } else {
            ["temperature", "humidity"].forEach(id => text(id, "—"));
            text("current-status", "No data");
            text("temperature-state", "No measurement");
            text("humidity-state", "No measurement");
            $("latest-details").innerHTML = '<p class="empty-state compact"><strong>No measurements yet</strong>Readings appear after an authenticated device POST.</p>';
        }

        const alert = data.current_alert;
        const level = data.current_alert_level;
        text("alert-level-badge", level ? `Technician Level ${level}` : "No notified level");
        $("alert-level-badge").className = `status-badge ${level ? "danger" : "neutral"}`;
        text("level-display", level ? `Technician Level ${level}` : (alert ? "Monitoring only" : "No active alert"));
        text("level-help", alert ? `Cycle #${alert.id} · ${App.statusLabels[alert.status]} · final recorded T=${alert.counter}` : "Level 3 → Level 2 → Level 1 supervisor");
        const nextThreshold = alert ? alert.next_escalation_counter : 4;
        const previousThreshold = Math.max(0, nextThreshold - 3);
        const progress = data.anomaly_counter < 4 ? (data.anomaly_counter / 4) * 100 : ((data.anomaly_counter - previousThreshold) / 3) * 100;
        $("counter-progress").style.width = `${Math.max(0, Math.min(100, progress))}%`;
        text("counter-help", data.anomaly_counter ? `Next notification threshold: T = ${nextThreshold}. A normal reading resets T to zero.` : "T = 0. First notification at T = 4; normal readings reset the cycle.");
        const providerLabels = {
            disabled: "Telephony disabled — alert events are recorded, but no real calls are placed.",
            simulation: "SIMULATION MODE — telephone attempts are explicitly marked simulated; no real calls are placed.",
            twilio: "Twilio configured — provider acceptance is recorded; completed calls require provider confirmation."
        };
        text("telephony-mode", providerLabels[data.telephony.mode] || `Telephony provider: ${data.telephony.mode}`);

        renderExposure(data.temperature_exposure);
        $("critical-banner").hidden = !data.critical_event;
        if (data.critical_event) {
            const critical = data.critical_event;
            text("critical-details", `More than 10 hours of abnormal temperature was recorded at ${App.formatDate(critical.critical_at)} (exposure #${critical.exposure_id}, ${App.duration(critical.duration_seconds)}).${critical.has_data_gap ? " Measurement gaps were also recorded; continuity is uncertain." : ""}`);
        }
        text("refresh-label", `Updated ${App.formatDate(data.server_time)}`);
    }

    async function loadDashboard() {
        if (loading) return;
        loading = true;
        App.setLoading($("refresh-dashboard"), true, "Refreshing…");
        try {
            const data = await App.api("/api/dashboard/");
            render(data);
            App.showError($("dashboard-error"), "");
        } catch (error) {
            App.showError($("dashboard-error"), App.formatErrors(error.data, "Dashboard data could not be loaded."));
            text("refresh-label", "Refresh failed");
        } finally {
            loading = false;
            App.setLoading($("refresh-dashboard"), false);
        }
    }

    $("refresh-dashboard").addEventListener("click", loadDashboard);
    loadDashboard();
    window.setInterval(() => { if (!document.hidden) loadDashboard(); }, 10000);
})();
