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
        initiated: "Accepté par le fournisseur",
        simulated: "Simulé — aucun appel réel",
        disabled: "Téléphonie désactivée",
        failed: "Échec"
    };
    const anomalyLabels = {
        temperature_too_low: "Température trop basse",
        temperature_too_high: "Température trop élevée",
        humidity_too_low: "Humidité trop basse",
        humidity_too_high: "Humidité trop élevée"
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
        "call.attempt": "Tentative d'appel téléphonique",
        "config.updated": "Configuration modifiée",
        "user.created": "Compte utilisateur créé",
        "user.updated": "Compte utilisateur modifié"
    };
    const fieldLabels = {
        name: "nom", min_temperature: "température minimale", max_temperature: "température maximale",
        min_humidity: "humidité minimale", max_humidity: "humidité maximale",
        measurement_interval_minutes: "intervalle de mesure", username: "nom d'utilisateur",
        password: "mot de passe", email: "e-mail", phone_number: "numéro de téléphone",
        technician_level: "niveau du technicien", is_active: "compte actif",
        temperature: "température", humidity: "humidité", detail: "détail",
        status: "état", start: "date de début", end: "date de fin", limit: "limite"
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
        return `<span class="status-badge ${safeStatus}">${escapeHtml(label || statusLabels[status] || status || "Inconnu")}</span>`;
    }

    function anomalies(codes) {
        if (!codes || !codes.length) return "—";
        return codes.map(code => `<span class="anomaly-code">${escapeHtml(anomalyLabels[code] || code)}</span>`).join("");
    }

    function toast(message, type = "success") {
        const region = document.getElementById("toast-region");
        if (!region) return;
        const element = document.createElement("div");
        element.className = `toast ${type}`;
        element.textContent = message;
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
        const request = {
            method: options.method || "GET",
            headers: { "Accept": "application/json", ...(options.headers || {}) },
            credentials: "same-origin"
        };
        if (options.body !== undefined) {
            request.headers["Content-Type"] = "application/json";
            request.headers["X-CSRFToken"] = window.COLDCHAIN.csrfToken;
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
            button.dataset.originalText = button.textContent;
            button.disabled = true;
            button.textContent = label;
        } else {
            button.disabled = false;
            button.textContent = button.dataset.originalText || button.textContent;
        }
    }

    function showError(element, message) {
        if (!element) return;
        element.textContent = message || "";
        element.hidden = !message;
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
    }

    window.App = {
        api, escapeHtml, formatDate, timeAgo, duration, badge, anomalies, toast,
        formatErrors, setLoading, showError, statusLabels, anomalyLabels, eventLabels
    };
})();
