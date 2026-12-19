(function () {
    "use strict";
    const $ = id => document.getElementById(id);
    let loading = false;
    let exposureTicker = null;

    function text(id, value) { $(id).textContent = value; }
    function setBadge(id, status, label, icon) {
        const element = $(id);
        element.className = `status-badge ${status}`;
        element.innerHTML = `<i class="fa-solid ${icon}" aria-hidden="true"></i>${App.escapeHtml(label)}`;
    }
    function hasAnomaly(measurement, parameter) {
        return Boolean(measurement && measurement.anomalies.some(code => code.startsWith(parameter)));
    }

    function renderExposure(exposure) {
        if (exposureTicker) window.clearInterval(exposureTicker);
        $("exposure-panel").classList.toggle("gap", Boolean(exposure && exposure.has_data_gap));
        if (!exposure) {
            text("exposure-duration", "0 h 00 min");
            text("exposure-details", "Aucun épisode de température anormale en cours.");
            return;
        }
        const fetchedAt = Date.now();
        const update = () => {
            const elapsed = Math.floor((Date.now() - fetchedAt) / 1000);
            text("exposure-duration", App.duration(exposure.duration_seconds + elapsed));
        };
        update();
        exposureTicker = window.setInterval(update, 1000);
        const gapWarning = exposure.has_data_gap ? " Des mesures manquent : la continuité est incertaine et cet épisode n'a pas été considéré comme sûr." : "";
        text("exposure-details", `Suivi continu de température anormale depuis le ${App.formatDate(exposure.started_at)}.${gapWarning}`);
    }

    function render(data) {
        const measurement = data.latest_measurement;
        const config = data.configuration;
        text("dashboard-subtitle", `${data.refrigerator} · Données en direct de Django`);
        text("temperature-range", `Plage acceptable : ${config.min_temperature}–${config.max_temperature} °C`);
        text("humidity-range", `Plage acceptable : ${config.min_humidity}–${config.max_humidity} % HR`);
        text("config-temperature", `${config.min_temperature} °C à ${config.max_temperature} °C`);
        text("config-humidity", `${config.min_humidity} % à ${config.max_humidity} % HR`);
        text("config-interval", config.measurement_interval_minutes === 1 ? "Toutes les minutes" : `Toutes les ${config.measurement_interval_minutes} minutes`);
        text("config-updated", App.formatDate(config.updated_at));
        text("active-alerts", data.active_alert_count);
        text("counter", data.anomaly_counter);
        text("last-measurement", App.timeAgo(data.seconds_since_measurement));
        $("stale-banner").hidden = !data.measurement_stale;
        setBadge(
            "sensor-state",
            data.measurement_stale ? "warning" : "normal",
            data.measurement_stale ? "Données obsolètes / manquantes" : "Mesures à jour",
            data.measurement_stale ? "fa-triangle-exclamation" : "fa-circle-check"
        );

        if (measurement) {
            text("temperature", Number(measurement.temperature).toFixed(1));
            text("humidity", Number(measurement.humidity).toFixed(1));
            const tempAbnormal = hasAnomaly(measurement, "temperature");
            const humidityAbnormal = hasAnomaly(measurement, "humidity");
            setBadge("temperature-state", tempAbnormal ? "danger" : "normal", tempAbnormal ? "Hors plage" : "Dans la plage", tempAbnormal ? "fa-triangle-exclamation" : "fa-circle-check");
            setBadge("humidity-state", humidityAbnormal ? "danger" : "normal", humidityAbnormal ? "Hors plage" : "Dans la plage", humidityAbnormal ? "fa-triangle-exclamation" : "fa-circle-check");
            text("current-status", App.statusLabels[measurement.status] || measurement.status);
            $("latest-details").innerHTML = `<dl>
                <div><dt>Enregistrée le</dt><dd>${App.escapeHtml(App.formatDate(measurement.date))}</dd></div>
                <div><dt>Réfrigérateur</dt><dd>${App.escapeHtml(measurement.refrigerator)}</dd></div>
                <div><dt>État de la mesure</dt><dd>${App.badge(measurement.status)}</dd></div>
                <div><dt>Informations sur l'anomalie</dt><dd>${App.anomalies(measurement.anomalies)}</dd></div>
            </dl>`;
        } else {
            ["temperature", "humidity"].forEach(id => text(id, "—"));
            text("current-status", "Aucune donnée");
            setBadge("temperature-state", "neutral", "Aucune mesure", "fa-circle-minus");
            setBadge("humidity-state", "neutral", "Aucune mesure", "fa-circle-minus");
            $("latest-details").innerHTML = '<p class="empty-state compact"><i class="fa-solid fa-inbox" aria-hidden="true"></i><strong>Aucune mesure</strong>Les mesures apparaîtront après une requête POST authentifiée du dispositif.</p>';
        }

        const statusCard = $("status-card");
        statusCard.classList.remove("accent-green", "accent-amber", "accent-red");
        if (!measurement || data.measurement_stale || measurement.status === "no_data") statusCard.classList.add("accent-amber");
        else if (measurement.status !== "normal") statusCard.classList.add("accent-red");
        else statusCard.classList.add("accent-green");

        const alert = data.current_alert;
        const level = data.current_alert_level;
        setBadge("alert-level-badge", level ? "danger" : "neutral", level ? `Technicien niveau ${level}` : "Aucun niveau notifié", level ? "fa-tower-broadcast" : "fa-circle-minus");
        text("level-display", level ? `Technicien niveau ${level}` : (alert ? "Surveillance uniquement" : "Aucune alerte active"));
        text("level-help", alert ? `Cycle n° ${alert.id} · ${App.statusLabels[alert.status]} · Dernier T enregistré = ${alert.counter}` : "Niveau 3, puis niveau 2, puis niveau 1 superviseur");
        document.querySelectorAll("#level-ladder .level-step").forEach(step => {
            step.classList.toggle("active", Number(step.dataset.level) === level);
        });
        const nextThreshold = alert ? alert.next_escalation_counter : 4;
        const previousThreshold = Math.max(0, nextThreshold - 3);
        const progress = data.anomaly_counter < 4 ? (data.anomaly_counter / 4) * 100 : ((data.anomaly_counter - previousThreshold) / 3) * 100;
        $("counter-progress").style.width = `${Math.max(0, Math.min(100, progress))}%`;
        text("counter-help", data.anomaly_counter ? `Prochain seuil de notification : T = ${nextThreshold}. Une mesure normale remet T à zéro.` : "T = 0. Première notification à T = 4 ; une mesure normale réinitialise le cycle.");
        const providerLabels = {
            disabled: "Alertes push désactivées — les alertes sont enregistrées, mais aucune notification n'est envoyée.",
            simulation: "MODE SIMULATION — les tentatives push sont marquées comme simulées ; aucun envoi réel.",
            webpush: "Web Push (VAPID) configuré — l'acceptation du service push est enregistrée ; l'affichage sur l'appareil n'est pas confirmé."
        };
        const providerText = providerLabels[data.push.mode] || `Fournisseur d'alertes push : ${data.push.mode}`;
        const subscriptionText = data.push.subscriptions
            ? `${data.push.subscriptions} appareil${data.push.subscriptions === 1 ? "" : "s"} abonné${data.push.subscriptions === 1 ? "" : "s"} sur ce compte.`
            : "Aucun appareil abonné sur ce compte.";
        text("push-mode", `${providerText} ${subscriptionText}`);

        renderExposure(data.temperature_exposure);
        $("critical-banner").hidden = !data.critical_event;
        if (data.critical_event) {
            const critical = data.critical_event;
            text("critical-details", `Plus de 10 heures de température anormale ont été enregistrées le ${App.formatDate(critical.critical_at)} (exposition n° ${critical.exposure_id}, ${App.duration(critical.duration_seconds)}).${critical.has_data_gap ? " Des interruptions de mesures ont aussi été enregistrées ; la continuité est incertaine." : ""}`);
        }
        text("refresh-label", `Mis à jour le ${App.formatDate(data.server_time)}`);
    }

    async function loadDashboard() {
        if (loading) return;
        loading = true;
        App.setLoading($("refresh-dashboard"), true, "Actualisation…");
        try {
            const data = await App.api("/api/dashboard/");
            render(data);
            App.showError($("dashboard-error"), "");
        } catch (error) {
            App.showError($("dashboard-error"), App.formatErrors(error.data, "Impossible de charger les données du tableau de bord."));
            text("refresh-label", "Échec de l'actualisation");
        } finally {
            loading = false;
            App.setLoading($("refresh-dashboard"), false);
        }
    }

    $("refresh-dashboard").addEventListener("click", loadDashboard);
    loadDashboard();
    window.setInterval(() => { if (!document.hidden) loadDashboard(); }, 10000);
})();
