(function () {
    "use strict";
    const eventIcons = {
        "alert.created": "fa-bell",
        "alert.escalated": "fa-tower-broadcast",
        "alert.stopped": "fa-circle-stop",
        "alert.resolved": "fa-circle-check",
        "push.attempt": "fa-bell",
        "push.test": "fa-paper-plane",
        "product.discard": "fa-triangle-exclamation",
        "exposure.started": "fa-hourglass-start",
        "exposure.resolved": "fa-hourglass-end",
        "exposure.data_gap": "fa-plug-circle-xmark",
        "config.updated": "fa-sliders",
        "user.created": "fa-user-plus",
        "user.updated": "fa-user-pen"
    };
    function eventTone(type) {
        if (type === "product.discard" || type === "exposure.data_gap") return "danger";
        if (type === "alert.stopped" || type === "alert.resolved") return "stopped";
        if (type === "push.attempt" || type === "push.test") return "info";
        if (type === "alert.created" || type === "alert.escalated") return "active";
        return "neutral";
    }
    function eventBadge(log) {
        const label = App.eventLabels[log.event_type] || log.event_type;
        const icon = eventIcons[log.event_type] || "fa-circle-info";
        return `<span class="status-badge ${eventTone(log.event_type)}"><i class="fa-solid ${icon}" aria-hidden="true"></i>${App.escapeHtml(label)}</span>`;
    }

    async function loadAudit() {
        const button = document.getElementById("refresh-audit");
        const rows = document.getElementById("audit-rows");
        App.setLoading(button, true, "Chargement…");
        rows.innerHTML = '<tr><td colspan="6" class="loading-cell"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>Chargement du journal d\'audit…</td></tr>';
        try {
            const filter = document.getElementById("audit-filter").value;
            const response = await App.api(`/api/audit/?limit=500${filter ? `&event_type=${encodeURIComponent(filter)}` : ""}`);
            document.getElementById("audit-count").textContent = `${response.data.length} événement${response.data.length === 1 ? "" : "s"} dans cette vue`;
            rows.innerHTML = response.data.length ? response.data.map(log => `<tr>
                <td>${App.escapeHtml(App.formatDate(log.created_at))}</td>
                <td>${eventBadge(log)}</td>
                <td>${log.alert_id ? `<a href="/alerts/?alert=${log.alert_id}">Alerte n° ${log.alert_id}</a>` : "—"}</td>
                <td>${log.exposure_id ? `Exposition n° ${log.exposure_id}` : "—"}</td>
                <td>${App.escapeHtml(log.actor)}</td>
                <td><code class="audit-details">${App.escapeHtml(JSON.stringify(log.details, null, 2))}</code></td>
            </tr>`).join("") : '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-clipboard-list" aria-hidden="true"></i><strong>Aucun événement d\'audit trouvé</strong>Les actions du système et des utilisateurs apparaîtront ici.</td></tr>';
            App.showError(document.getElementById("audit-error"), "");
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>Impossible de charger le journal d\'audit.</td></tr>';
            App.showError(document.getElementById("audit-error"), App.formatErrors(error.data));
        } finally {
            App.setLoading(button, false);
        }
    }
    document.getElementById("audit-filter").addEventListener("change", loadAudit);
    document.getElementById("refresh-audit").addEventListener("click", loadAudit);
    loadAudit();
})();
