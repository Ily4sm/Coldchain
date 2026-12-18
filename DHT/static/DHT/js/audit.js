(function () {
    "use strict";
    async function loadAudit() {
        const button = document.getElementById("refresh-audit");
        const rows = document.getElementById("audit-rows");
        App.setLoading(button, true, "Chargement…");
        rows.innerHTML = '<tr><td colspan="6" class="loading-cell"><span class="spinner"></span>Chargement du journal d\'audit…</td></tr>';
        try {
            const filter = document.getElementById("audit-filter").value;
            const response = await App.api(`/api/audit/?limit=500${filter ? `&event_type=${encodeURIComponent(filter)}` : ""}`);
            document.getElementById("audit-count").textContent = `${response.data.length} événement${response.data.length === 1 ? "" : "s"} dans cette vue`;
            rows.innerHTML = response.data.length ? response.data.map(log => {
                const status = log.event_type === "product.discard" ? "danger" : (log.event_type === "call.attempt" ? "info" : "neutral");
                return `<tr><td>${App.escapeHtml(App.formatDate(log.created_at))}</td><td>${App.badge(status, App.eventLabels[log.event_type] || log.event_type)}</td><td>${log.alert_id ? `<a href="/alerts/">Alerte n° ${log.alert_id}</a>` : "—"}</td><td>${log.exposure_id ? `Exposition n° ${log.exposure_id}` : "—"}</td><td>${App.escapeHtml(log.actor)}</td><td><code class="audit-details">${App.escapeHtml(JSON.stringify(log.details, null, 2))}</code></td></tr>`;
            }).join("") : '<tr><td colspan="6" class="empty-state"><strong>Aucun événement d\'audit trouvé</strong>Les actions du système et des utilisateurs apparaîtront ici.</td></tr>';
            App.showError(document.getElementById("audit-error"), "");
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="6" class="empty-state">Impossible de charger le journal d\'audit.</td></tr>';
            App.showError(document.getElementById("audit-error"), App.formatErrors(error.data));
        } finally {
            App.setLoading(button, false);
        }
    }
    document.getElementById("audit-filter").addEventListener("change", loadAudit);
    document.getElementById("refresh-audit").addEventListener("click", loadAudit);
    loadAudit();
})();
