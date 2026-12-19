(function () {
    "use strict";
    let currentPage = 1;
    let pageCount = 1;
    let chartData = [];

    function drawChart(canvasId, emptyId, data, field, color, parameter) {
        const canvas = document.getElementById(canvasId);
        const empty = document.getElementById(emptyId);
        empty.hidden = data.length > 0;
        canvas.hidden = data.length === 0;
        if (!data.length) return;
        const bounds = canvas.getBoundingClientRect();
        const ratio = window.devicePixelRatio || 1;
        canvas.width = Math.max(1, Math.floor(bounds.width * ratio));
        canvas.height = Math.max(1, Math.floor(bounds.height * ratio));
        const context = canvas.getContext("2d");
        context.scale(ratio, ratio);
        const width = bounds.width, height = bounds.height;
        const pad = { left: 43, right: 14, top: 15, bottom: 34 };
        const values = data.map(item => Number(item[field]));
        let minimum = Math.min(...values), maximum = Math.max(...values);
        if (minimum === maximum) { minimum -= 1; maximum += 1; }
        const margin = (maximum - minimum) * .15;
        minimum -= margin; maximum += margin;
        const x = index => pad.left + (data.length === 1 ? (width - pad.left - pad.right) / 2 : index * (width - pad.left - pad.right) / (data.length - 1));
        const y = value => pad.top + (maximum - value) * (height - pad.top - pad.bottom) / (maximum - minimum);
        context.font = "10px Segoe UI, sans-serif";
        context.fillStyle = "#7a8d9b";
        context.strokeStyle = "#e6ecef";
        context.lineWidth = 1;
        for (let line = 0; line <= 4; line++) {
            const value = minimum + (maximum - minimum) * line / 4;
            const py = y(value);
            context.beginPath(); context.moveTo(pad.left, py); context.lineTo(width - pad.right, py); context.stroke();
            context.fillText(value.toFixed(1), 5, py + 3);
        }
        context.strokeStyle = color;
        context.lineWidth = 2;
        context.lineJoin = "round";
        context.beginPath();
        values.forEach((value, index) => { if (index === 0) context.moveTo(x(index), y(value)); else context.lineTo(x(index), y(value)); });
        context.stroke();
        data.forEach((item, index) => {
            const abnormal = item.anomalies.some(code => code.startsWith(parameter));
            if (abnormal || data.length <= 30) {
                context.fillStyle = abnormal ? "#b42335" : color;
                context.beginPath(); context.arc(x(index), y(values[index]), abnormal ? 3.5 : 2.3, 0, Math.PI * 2); context.fill();
            }
        });
        context.fillStyle = "#7a8d9b";
        const labelIndexes = [...new Set([0, Math.floor((data.length - 1) / 2), data.length - 1])];
        labelIndexes.forEach(index => {
            const date = new Date(data[index].date);
            const label = new Intl.DateTimeFormat("fr-FR", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }).format(date);
            const px = Math.min(width - pad.right - 75, Math.max(pad.left, x(index) - 35));
            context.fillText(label, px, height - 10);
        });
    }

    function drawCharts() {
        drawChart("temperature-chart", "temperature-chart-empty", chartData, "temperature", "#1688a5", "temperature");
        drawChart("humidity-chart", "humidity-chart-empty", chartData, "humidity", "#6978cf", "humidity");
    }

    function query() {
        const params = new URLSearchParams({ page: currentPage, page_size: 50 });
        const start = document.getElementById("history-start").value;
        const end = document.getElementById("history-end").value;
        if (start) params.set("start", start);
        if (end) params.set("end", end);
        return params;
    }

    async function loadHistory() {
        const rows = document.getElementById("history-rows");
        rows.innerHTML = '<tr><td colspan="6" class="loading-cell"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>Chargement des mesures…</td></tr>';
        try {
            const data = await App.api(`/api/history/?${query()}`);
            pageCount = data.num_pages;
            currentPage = data.page;
            chartData = data.chart_data;
            document.getElementById("history-count").textContent = `${data.count} mesure${data.count === 1 ? "" : "s"}`;
            rows.innerHTML = data.results.length ? data.results.map(item => `<tr>
                <td>${App.escapeHtml(App.formatDate(item.date))}</td><td>${App.escapeHtml(item.refrigerator)}</td>
                <td><strong>${Number(item.temperature).toFixed(1)} °C</strong></td><td><strong>${Number(item.humidity).toFixed(1)} %</strong></td>
                <td>${App.badge(item.status)}</td><td>${App.anomalies(item.anomalies)}</td>
            </tr>`).join("") : '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-inbox" aria-hidden="true"></i><strong>Aucune mesure trouvée</strong>Élargissez la période ou attendez une mesure du dispositif.</td></tr>';
            document.getElementById("history-page").textContent = `Page ${data.page} sur ${data.num_pages}`;
            document.getElementById("history-prev").disabled = data.page <= 1;
            document.getElementById("history-next").disabled = data.page >= data.num_pages;
            App.showError(document.getElementById("history-error"), "");
            drawCharts();
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>Impossible de charger l\'historique des mesures.</td></tr>';
            App.showError(document.getElementById("history-error"), App.formatErrors(error.data));
            chartData = [];
            drawCharts();
        }
    }

    document.getElementById("history-filter-form").addEventListener("submit", event => {
        event.preventDefault();
        const start = document.getElementById("history-start").value;
        const end = document.getElementById("history-end").value;
        if (start && end && start > end) {
            App.showError(document.getElementById("history-error"), "La date de début doit précéder la date de fin.");
            return;
        }
        currentPage = 1;
        loadHistory();
    });
    document.getElementById("reset-history").addEventListener("click", () => {
        document.getElementById("history-start").value = "";
        document.getElementById("history-end").value = "";
        currentPage = 1;
        loadHistory();
    });
    document.getElementById("history-prev").addEventListener("click", () => { if (currentPage > 1) { currentPage--; loadHistory(); } });
    document.getElementById("history-next").addEventListener("click", () => { if (currentPage < pageCount) { currentPage++; loadHistory(); } });
    document.getElementById("export-csv").addEventListener("click", async event => {
        const button = event.currentTarget;
        const period = document.getElementById("export-period").value;
        App.setLoading(button, true, "Préparation…");
        try {
            const response = await fetch(`/export/csv/?period=${encodeURIComponent(period)}`, { credentials: "same-origin", headers: { "Accept": "text/csv, */*;q=0.8" } });
            if (response.status === 401) { window.location.assign("/login/?next=/history/"); return; }
            if (!response.ok) {
                let message = "Échec de l'export CSV.";
                try { message = App.formatErrors(await response.json()); } catch (_) { /* conserver le message par défaut */ }
                throw new Error(message);
            }
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = `mesures_coldchain_${period}_mois.csv`;
            document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
            App.toast(`CSV téléchargé pour ${period === "1" ? "le dernier mois" : `les ${period} derniers mois`}.`);
        } catch (error) {
            App.toast(error.message || "Échec de l'export CSV.", "error");
        } finally {
            App.setLoading(button, false);
        }
    });
    let resizeTimer;
    window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawCharts, 150); });
    loadHistory();
})();
