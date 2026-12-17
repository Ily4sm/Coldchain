(function () {
    "use strict";

    const statusLabels = {
        normal: "Normal",
        temperature: "Temperature anomaly",
        humidity: "Humidity anomaly",
        multiple: "Multiple anomalies",
        no_data: "No data",
        monitoring: "Monitoring",
        active: "Active",
        resolved: "Resolved",
        stopped: "Stopped",
        pending: "Pending",
        initiated: "Provider accepted",
        simulated: "Simulated — no real call",
        disabled: "Telephony disabled",
        failed: "Failed"
    };
    const anomalyLabels = {
        temperature_too_low: "Temperature too low",
        temperature_too_high: "Temperature too high",
        humidity_too_low: "Humidity too low",
        humidity_too_high: "Humidity too high"
    };
    const eventLabels = {
        "alert.created": "Alert created / first escalation",
        "alert.escalated": "Alert escalated",
        "alert.stopped": "Alert stopped",
        "alert.resolved": "Alert resolved",
        "exposure.started": "Temperature exposure started",
        "exposure.resolved": "Temperature exposure ended",
        "exposure.data_gap": "Measurement data gap",
        "product.discard": "PRODUCT MUST BE DISCARDED",
        "call.attempt": "Telephone call attempt",
        "config.updated": "Configuration updated",
        "user.created": "User account created",
        "user.updated": "User account updated"
    };

    function escapeHtml(value) {
        return String(value ?? "").replace(/[&<>'"]/g, character => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"
        })[character]);
    }

    function formatDate(value) {
        if (!value) return "—";
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return "Invalid date";
        return new Intl.DateTimeFormat("en-GB", {
            year: "numeric", month: "short", day: "2-digit", hour: "2-digit",
            minute: "2-digit", second: "2-digit", hour12: false, timeZone: "UTC",
            timeZoneName: "short"
        }).format(date);
    }

    function timeAgo(seconds) {
        if (seconds === null || seconds === undefined) return "No measurement received";
        if (seconds < 10) return "Received just now";
        if (seconds < 60) return `Received ${seconds} seconds ago`;
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) return `Received ${minutes} min ago`;
        const hours = Math.floor(minutes / 60);
        if (hours < 24) return `Received ${hours}h ${minutes % 60}m ago`;
        const days = Math.floor(hours / 24);
        return `Received ${days}d ${hours % 24}h ago`;
    }

    function duration(totalSeconds) {
        const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0));
        const days = Math.floor(seconds / 86400);
        const hours = Math.floor((seconds % 86400) / 3600);
        const minutes = Math.floor((seconds % 3600) / 60);
        const secs = seconds % 60;
        if (days) return `${days}d ${hours}h ${minutes}m`;
        if (hours) return `${hours}h ${String(minutes).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`;
        return `${minutes}m ${String(secs).padStart(2, "0")}s`;
    }

    function badge(status, label) {
        const safeStatus = /^[a-z_]+$/.test(status || "") ? status : "neutral";
        return `<span class="status-badge ${safeStatus}">${escapeHtml(label || statusLabels[status] || status || "Unknown")}</span>`;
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

    function formatErrors(data, fallback = "The request could not be completed.") {
        if (!data) return fallback;
        if (typeof data === "string") return data;
        if (data.detail) return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
        const messages = [];
        function collect(value, prefix) {
            if (Array.isArray(value)) value.forEach(item => collect(item, prefix));
            else if (value && typeof value === "object") Object.entries(value).forEach(([key, item]) => collect(item, key));
            else messages.push(`${prefix ? prefix.replaceAll("_", " ") + ": " : ""}${value}`);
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
            throw { status: 0, data: { detail: "Cannot reach Django. Check your connection and try again." } };
        }
        if (response.status === 401) {
            const next = encodeURIComponent(window.location.pathname + window.location.search);
            window.location.assign(`/login/?next=${next}`);
            throw { status: 401, data: { detail: "Your session has expired. Redirecting to sign in…" } };
        }
        const contentType = response.headers.get("content-type") || "";
        let data = null;
        if (response.status !== 204) {
            data = contentType.includes("json") ? await response.json() : await response.text();
        }
        if (!response.ok) throw { status: response.status, data };
        return data;
    }

    function setLoading(button, loading, label = "Working…") {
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
