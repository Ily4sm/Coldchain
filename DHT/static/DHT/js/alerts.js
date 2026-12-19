(function () {
    "use strict";
    const list = document.getElementById("alerts-list");
    const dialog = document.getElementById("stop-dialog");
    let targetAlertId = Number(new URLSearchParams(window.location.search).get("alert")) || null;
    if (targetAlertId !== null && (!Number.isInteger(targetAlertId) || targetAlertId <= 0)) targetAlertId = null;

    function revealTargetedAlert() {
        if (!targetAlertId) return;
        const id = targetAlertId;
        targetAlertId = null;
        const card = list.querySelector(`[data-alert-card="${id}"]`);
        if (!card) return;
        card.classList.add("targeted");
        const details = document.getElementById(`alert-details-${id}`);
        const button = card.querySelector(".toggle-details");
        if (details) details.hidden = false;
        if (button) {
            button.setAttribute("aria-expanded", "true");
            const label = button.querySelector("span");
            if (label) label.textContent = "Masquer";
            const icon = button.querySelector("i");
            if (icon) icon.className = "fa-solid fa-chevron-up";
        }
        const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.requestAnimationFrame(() => {
            card.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
        });
    }

    function timeline(alert) {
        if (!alert.logs.length) return '<p class="empty-state compact"><i class="fa-solid fa-clock-rotate-left" aria-hidden="true"></i>Aucun événement d\'audit enregistré.</p>';
        return `<ul class="detail-list">${alert.logs.map(log => `<li>
            <strong>${App.escapeHtml(App.eventLabels[log.event_type] || log.event_type)}</strong>
            <span>${App.escapeHtml(App.formatDate(log.created_at))} · ${App.escapeHtml(log.actor)}</span>
            <code>${App.escapeHtml(JSON.stringify(log.details))}</code>
        </li>`).join("")}</ul>`;
    }

    function pushAttempts(alert) {
        const attempts = alert.push_attempts || [];
        if (!attempts.length) return '<p class="empty-state compact"><i class="fa-solid fa-bell-slash" aria-hidden="true"></i>Aucune notification push pour ce cycle d\'alerte.</p>';
        return attempts.map(item => `<div class="call-record">
            ${App.badge(item.status)}
            <strong>Niveau ${item.technician_level} · ${App.escapeHtml(item.recipient_name)}</strong>
            <p>Appareil ${App.escapeHtml(item.endpoint)} · ${App.escapeHtml(item.provider)} · ${App.escapeHtml(App.formatDate(item.attempted_at))}</p>
            <p>${App.escapeHtml(item.error || "Aucune erreur push enregistrée.")}</p>
            ${item.provider_reference ? `<p>Référence : ${App.escapeHtml(item.provider_reference)}</p>` : ""}
        </div>`).join("");
    }

    function alertTypeIcon(alert) {
        if (alert.anomaly_type === "temperature") return "fa-temperature-high";
        if (alert.anomaly_type === "humidity") return "fa-droplet";
        return "fa-triangle-exclamation";
    }

    function alertCard(alert) {
        const stop = alert.status === "active" && window.COLDCHAIN.canStopAlerts
            ? `<button class="button button-danger button-small stop-alert" data-alert-id="${alert.id}"><i class="fa-solid fa-circle-stop" aria-hidden="true"></i>Arrêter l'alerte</button>` : "";
        const stopAudit = alert.status === "stopped" ? `<div class="stop-audit"><strong>Arrêtée par ${App.escapeHtml(alert.stopped_by || "Inconnu")}</strong> le ${App.escapeHtml(App.formatDate(alert.stopped_at))}. Niveau précédent : ${alert.previous_alert_level ?? "—"}.<br>${App.escapeHtml(alert.stop_reason || "Aucun motif renseigné.")}</div>` : "";
        return `<article class="alert-card ${alert.status}" data-alert-card="${alert.id}">
            <div class="alert-card-main">
                <div>
                    <div class="alert-heading-row">
                        <span class="alert-type-icon" aria-hidden="true"><i class="fa-solid ${alertTypeIcon(alert)}"></i></span>
                        <div class="alert-title"><h3>Cycle d'alerte n° ${alert.id}</h3>${App.badge(alert.status)}</div>
                    </div>
                    <p class="alert-subtitle">${App.escapeHtml(App.statusLabels[alert.anomaly_type] || alert.anomaly_type)} · Débuté le ${App.escapeHtml(App.formatDate(alert.created_at))}</p>
                </div>
                <div class="alert-stat"><span>T actuel / final</span><strong>${alert.counter}</strong></div>
                <div class="alert-stat"><span>Niveau du technicien</span><strong>${alert.current_level ? `Niveau ${alert.current_level}` : "Non déclenchée"}</strong></div>
                <div class="alert-stat"><span>Dernière mesure</span><strong>${App.escapeHtml(App.formatDate(alert.last_measurement_at))}</strong></div>
                <div class="alert-actions">
                    <button class="button button-ghost button-small toggle-details" data-alert-id="${alert.id}" aria-expanded="false"><i class="fa-solid fa-chevron-down" aria-hidden="true"></i><span>Détails</span></button>${stop}
                </div>
            </div>
            <div class="alert-details" id="alert-details-${alert.id}" hidden>
                <div class="alert-details-grid"><section><h3>Historique d'escalade et d'audit</h3>${timeline(alert)}</section><section><h3>Notifications push</h3>${pushAttempts(alert)}${stopAudit}</section></div>
            </div>
        </article>`;
    }

    async function loadAlerts() {
        const button = document.getElementById("refresh-alerts");
        App.setLoading(button, true, "Chargement…");
        document.getElementById("alerts-loading").hidden = false;
        list.hidden = true;
        document.getElementById("alerts-empty").hidden = true;
        try {
            const filter = document.getElementById("alert-filter").value;
            const response = await App.api(`/api/alerts/${filter ? `?status=${encodeURIComponent(filter)}` : ""}`);
            list.innerHTML = response.data.map(alertCard).join("");
            list.hidden = !response.data.length;
            document.getElementById("alerts-empty").hidden = Boolean(response.data.length);
            document.getElementById("open-alert-count").textContent = response.active_count ?? response.data.filter(alert => alert.status === "active").length;
            App.showError(document.getElementById("alerts-error"), "");
            revealTargetedAlert();
        } catch (error) {
            App.showError(document.getElementById("alerts-error"), App.formatErrors(error.data));
            list.innerHTML = "";
        } finally {
            document.getElementById("alerts-loading").hidden = true;
            App.setLoading(button, false);
        }
    }

    list.addEventListener("click", event => {
        const detailsButton = event.target.closest(".toggle-details");
        if (detailsButton) {
            const details = document.getElementById(`alert-details-${detailsButton.dataset.alertId}`);
            details.hidden = !details.hidden;
            detailsButton.setAttribute("aria-expanded", String(!details.hidden));
            detailsButton.querySelector("span").textContent = details.hidden ? "Détails" : "Masquer";
            detailsButton.querySelector("i").className = details.hidden ? "fa-solid fa-chevron-down" : "fa-solid fa-chevron-up";
            return;
        }
        const stopButton = event.target.closest(".stop-alert");
        if (stopButton) {
            document.getElementById("stop-alert-id").value = stopButton.dataset.alertId;
            document.getElementById("stop-alert-number").textContent = `n° ${stopButton.dataset.alertId}`;
            document.getElementById("stop-reason").value = "";
            App.showError(document.getElementById("stop-error"), "");
            dialog.showModal();
            document.getElementById("stop-reason").focus();
        }
    });

    App.closeOnBackdrop(dialog);
    dialog.querySelectorAll(".dialog-close").forEach(button => button.addEventListener("click", () => dialog.close()));
    document.getElementById("stop-alert-form").addEventListener("submit", async event => {
        event.preventDefault();
        const id = document.getElementById("stop-alert-id").value;
        const button = document.getElementById("confirm-stop");
        App.setLoading(button, true, "Arrêt en cours…");
        try {
            await App.api(`/api/alerts/${id}/stop/`, { method: "POST", body: { reason: document.getElementById("stop-reason").value.trim() } });
            dialog.close();
            App.toast("Alerte arrêtée. Les mesures et le suivi de l'exposition continuent.");
            await loadAlerts();
        } catch (error) {
            App.showError(document.getElementById("stop-error"), App.formatErrors(error.data));
        } finally {
            App.setLoading(button, false);
        }
    });
    document.getElementById("alert-filter").addEventListener("change", loadAlerts);
    document.getElementById("refresh-alerts").addEventListener("click", loadAlerts);
    if (targetAlertId) document.getElementById("alert-filter").value = "";
    loadAlerts();
})();
