(function () {
    "use strict";

    const statusLabels = {
        normal: "Normal",
        temperature: "Anomalie de température",
        humidity: "Anomalie d'humidité",
        multiple: "Anomalies multiples",
        no_data: "Aucune donnée",
        monitoring: "Surveillance",
        active: "Active",
        resolved: "Résolue",
        stopped: "Arrêtée",
        pending: "En attente",
        sent: "Accepté par le service push",
        simulated: "Simulé — aucun envoi réel",
        disabled: "Alertes push désactivées",
        failed: "Échec"
    };
    const statusIcons = {
        normal: "fa-circle-check",
        success: "fa-circle-check",
        resolved: "fa-circle-check",
        sent: "fa-bell",
        warning: "fa-clock",
        monitoring: "fa-clock",
        pending: "fa-clock",
        critical: "fa-triangle-exclamation",
        danger: "fa-triangle-exclamation",
        active: "fa-triangle-exclamation",
        failed: "fa-circle-xmark",
        multiple: "fa-triangle-exclamation",
        temperature: "fa-temperature-high",
        humidity: "fa-droplet",
        no_data: "fa-circle-question",
        info: "fa-circle-info",
        simulated: "fa-flask",
        stopped: "fa-circle-stop",
        disabled: "fa-plug-circle-xmark",
        neutral: "fa-circle-minus",
        technician: "fa-screwdriver-wrench",
        administrator: "fa-user-shield",
        viewer: "fa-eye"
    };
    const anomalyLabels = {
        temperature_too_low: "Température trop basse",
        temperature_too_high: "Température trop élevée",
        humidity_too_low: "Humidité trop basse",
        humidity_too_high: "Humidité trop élevée"
    };
    const anomalyIcons = {
        temperature_too_low: "fa-temperature-low",
        temperature_too_high: "fa-temperature-high",
        humidity_too_low: "fa-droplet-slash",
        humidity_too_high: "fa-droplet"
    };
    const eventLabels = {
        "alert.created": "Alerte créée / première escalade",
        "alert.escalated": "Alerte escaladée",
        "alert.stopped": "Alerte arrêtée",
        "alert.resolved": "Alerte résolue",
        "exposure.started": "Exposition en température démarrée",
        "exposure.resolved": "Exposition en température terminée",
        "exposure.data_gap": "Interruption des mesures",
        "product.discard": "LE PRODUIT DOIT ÊTRE ÉLIMINÉ",
        "push.attempt": "Notification push",
        "push.test": "Test de notification push",
        "config.updated": "Configuration modifiée",
        "user.created": "Compte utilisateur créé",
        "user.updated": "Compte utilisateur modifié"
    };
    const fieldLabels = {
        name: "nom", min_temperature: "température minimale", max_temperature: "température maximale",
        min_humidity: "humidité minimale", max_humidity: "humidité maximale",
        measurement_interval_minutes: "intervalle de mesure", username: "nom d'utilisateur",
        password: "mot de passe", email: "e-mail",
        technician_level: "niveau du technicien", is_active: "compte actif",
        endpoint: "point de terminaison push", p256dh: "clé publique push", auth: "secret push",
        temperature: "température", humidity: "humidité", detail: "détail",
        status: "état", start: "date de début", end: "date de fin", limit: "limite"
    };
    const noticeIcons = {
        success: "fa-circle-check",
        info: "fa-circle-info",
        warning: "fa-triangle-exclamation",
        error: "fa-circle-exclamation",
        danger: "fa-circle-exclamation"
    };

    function escapeHtml(value) {
        return String(value ?? "").replace(/[&<>'"]/g, character => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"
        })[character]);
    }

    function formatDate(value) {
        if (!value) return "—";
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return "Date non valide";
        return new Intl.DateTimeFormat("fr-FR", {
            year: "numeric", month: "short", day: "2-digit", hour: "2-digit",
            minute: "2-digit", second: "2-digit", hour12: false, timeZone: "UTC",
            timeZoneName: "short"
        }).format(date);
    }

    function timeAgo(seconds) {
        if (seconds === null || seconds === undefined) return "Aucune mesure reçue";
        if (seconds < 10) return "Reçue à l'instant";
        if (seconds < 60) return `Reçue il y a ${seconds} s`;
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) return `Reçue il y a ${minutes} min`;
        const hours = Math.floor(minutes / 60);
        if (hours < 24) return `Reçue il y a ${hours} h ${minutes % 60} min`;
        const days = Math.floor(hours / 24);
        return `Reçue il y a ${days} j ${hours % 24} h`;
    }

    function duration(totalSeconds) {
        const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0));
        const days = Math.floor(seconds / 86400);
        const hours = Math.floor((seconds % 86400) / 3600);
        const minutes = Math.floor((seconds % 3600) / 60);
        const secs = seconds % 60;
        if (days) return `${days} j ${hours} h ${minutes} min`;
        if (hours) return `${hours} h ${String(minutes).padStart(2, "0")} min ${String(secs).padStart(2, "0")} s`;
        return `${minutes} min ${String(secs).padStart(2, "0")} s`;
    }

    function badge(status, label) {
        const safeStatus = /^[a-z_]+$/.test(status || "") ? status : "neutral";
        const icon = statusIcons[safeStatus] || "fa-circle";
        return `<span class="status-badge ${safeStatus}"><i class="fa-solid ${icon}" aria-hidden="true"></i>${escapeHtml(label || statusLabels[status] || status || "Inconnu")}</span>`;
    }

    function anomalies(codes) {
        if (!codes || !codes.length) return "—";
        return codes.map(code => `<span class="anomaly-code"><i class="fa-solid ${anomalyIcons[code] || "fa-triangle-exclamation"}" aria-hidden="true"></i>${escapeHtml(anomalyLabels[code] || code)}</span>`).join("");
    }

    function toast(message, type = "success") {
        const region = document.getElementById("toast-region");
        if (!region) return;
        const element = document.createElement("div");
        element.className = `toast ${type}`;
        const icon = document.createElement("i");
        icon.className = `fa-solid ${noticeIcons[type] || noticeIcons.info}`;
        icon.setAttribute("aria-hidden", "true");
        const span = document.createElement("span");
        span.textContent = message;
        element.append(icon, span);
        region.appendChild(element);
        window.setTimeout(() => element.remove(), 5000);
    }

    function formatErrors(data, fallback = "La demande n'a pas pu aboutir.") {
        if (!data) return fallback;
        if (typeof data === "string") return data;
        if (data.detail) return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
        const messages = [];
        function collect(value, prefix) {
            if (Array.isArray(value)) value.forEach(item => collect(item, prefix));
            else if (value && typeof value === "object") Object.entries(value).forEach(([key, item]) => collect(item, key));
            else messages.push(`${prefix ? (fieldLabels[prefix] || prefix.replaceAll("_", " ")) + " : " : ""}${value}`);
        }
        collect(data, "");
        return messages.join("\n") || fallback;
    }

    async function api(url, options = {}) {
        const method = (options.method || "GET").toUpperCase();
        const request = {
            method,
            headers: { "Accept": "application/json", ...(options.headers || {}) },
            credentials: "same-origin"
        };
        if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes(method)) {
            request.headers["X-CSRFToken"] = window.COLDCHAIN.csrfToken;
        }
        if (options.body !== undefined) {
            request.headers["Content-Type"] = "application/json";
            request.body = JSON.stringify(options.body);
        }
        let response;
        try {
            response = await fetch(url, request);
        } catch (error) {
            throw { status: 0, data: { detail: "Impossible de contacter Django. Vérifiez votre connexion et réessayez." } };
        }
        if (response.status === 401) {
            const next = encodeURIComponent(window.location.pathname + window.location.search);
            window.location.assign(`/login/?next=${next}`);
            throw { status: 401, data: { detail: "Votre session a expiré. Redirection vers la connexion…" } };
        }
        const contentType = response.headers.get("content-type") || "";
        let data = null;
        if (response.status !== 204) {
            data = contentType.includes("json") ? await response.json() : await response.text();
        }
        if (!response.ok) throw { status: response.status, data };
        return data;
    }

    function setLoading(button, loading, label = "Traitement…") {
        if (!button) return;
        if (loading) {
            if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
            button.disabled = true;
            const icon = document.createElement("i");
            icon.className = "fa-solid fa-spinner fa-spin";
            icon.setAttribute("aria-hidden", "true");
            const span = document.createElement("span");
            span.textContent = label;
            button.replaceChildren(icon, span);
        } else {
            button.disabled = false;
            if (button.dataset.originalHtml !== undefined) {
                button.innerHTML = button.dataset.originalHtml;
                delete button.dataset.originalHtml;
            }
        }
    }

    function showError(element, message) {
        if (!element) return;
        element.replaceChildren();
        if (!message) {
            element.hidden = true;
            return;
        }
        const icon = document.createElement("i");
        icon.className = "fa-solid fa-circle-exclamation";
        icon.setAttribute("aria-hidden", "true");
        element.append(icon, document.createTextNode(message));
        element.hidden = false;
    }

    function showNotice(element, message, type = "info") {
        if (!element) return;
        element.replaceChildren();
        if (!message) {
            element.hidden = true;
            return;
        }
        element.className = `alert-box ${type}`;
        const icon = document.createElement("i");
        icon.className = `fa-solid ${noticeIcons[type] || noticeIcons.info}`;
        icon.setAttribute("aria-hidden", "true");
        const text = document.createElement("div");
        text.textContent = message;
        element.append(icon, text);
        element.hidden = false;
    }

    function closeOnBackdrop(dialog) {
        if (!dialog) return;
        dialog.addEventListener("click", event => {
            if (event.target === dialog) dialog.close();
        });
    }

    const menuButton = document.getElementById("menu-button");
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebar-backdrop");
    function closeMenu() {
        if (!sidebar) return;
        sidebar.classList.remove("open");
        if (backdrop) backdrop.hidden = true;
        if (menuButton) menuButton.setAttribute("aria-expanded", "false");
    }
    if (menuButton && sidebar && backdrop) {
        menuButton.addEventListener("click", () => {
            const open = sidebar.classList.toggle("open");
            backdrop.hidden = !open;
            menuButton.setAttribute("aria-expanded", String(open));
        });
        backdrop.addEventListener("click", closeMenu);
        sidebar.querySelectorAll("a").forEach(link => link.addEventListener("click", closeMenu));
        window.addEventListener("keydown", event => {
            if (event.key === "Escape" && sidebar.classList.contains("open")) closeMenu();
        });
    }

    window.App = {
        api, escapeHtml, formatDate, timeAgo, duration, badge, anomalies, toast,
        formatErrors, setLoading, showError, showNotice, closeOnBackdrop,
        statusLabels, anomalyLabels, eventLabels
    };
})();
