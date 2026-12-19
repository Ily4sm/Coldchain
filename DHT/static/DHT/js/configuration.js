(function () {
    "use strict";
    const form = document.getElementById("configuration-form");
    const fields = ["name", "min_temperature", "max_temperature", "min_humidity", "max_humidity", "measurement_interval_minutes"];
    let savedData = null;
    let savedValues = null;

    function snapshot() {
        const values = {};
        fields.forEach(field => { values[field] = document.getElementById(field).value; });
        return values;
    }

    function updateDirty() {
        const dirty = Boolean(savedValues) && JSON.stringify(snapshot()) !== JSON.stringify(savedValues);
        document.getElementById("unsaved-indicator").hidden = !dirty;
    }

    function populate(data) {
        savedData = data;
        fields.forEach(field => { document.getElementById(field).value = data[field]; });
        savedValues = snapshot();
        document.getElementById("config-updated-at").textContent = App.formatDate(data.updated_at);
        updateDirty();
    }

    async function load() {
        try {
            populate(await App.api("/api/configuration/"));
            App.showNotice(document.getElementById("config-message"), "", "info");
        } catch (error) {
            const message = document.getElementById("config-message");
            message.className = "alert-box danger";
            App.showError(message, App.formatErrors(error.data));
        }
    }

    function payload() {
        return {
            name: document.getElementById("name").value.trim(),
            min_temperature: Number(document.getElementById("min_temperature").value),
            max_temperature: Number(document.getElementById("max_temperature").value),
            min_humidity: Number(document.getElementById("min_humidity").value),
            max_humidity: Number(document.getElementById("max_humidity").value),
            measurement_interval_minutes: Number(document.getElementById("measurement_interval_minutes").value)
        };
    }

    form.addEventListener("input", updateDirty);
    form.addEventListener("change", updateDirty);

    form.addEventListener("submit", async event => {
        event.preventDefault();
        const errorElement = document.getElementById("config-errors");
        App.showError(errorElement, "");
        if (!form.reportValidity()) return;
        const values = payload();
        const errors = [];
        if (values.min_temperature >= values.max_temperature) errors.push("La température maximale doit être supérieure à la température minimale.");
        if (values.min_humidity >= values.max_humidity) errors.push("L'humidité maximale doit être supérieure à l'humidité minimale.");
        if (errors.length) { App.showError(errorElement, errors.join("\n")); return; }
        const button = document.getElementById("save-config");
        App.setLoading(button, true, "Enregistrement…");
        try {
            const result = await App.api("/api/configuration/", { method: "PUT", body: values });
            populate(result);
            App.toast("Configuration enregistrée et événement d'audit créé.");
            App.showNotice(document.getElementById("config-message"), "Configuration enregistrée dans Django. L'ESP8266 récupérera le nouvel intervalle depuis l'API.", "success");
        } catch (error) {
            App.showError(errorElement, App.formatErrors(error.data));
        } finally {
            App.setLoading(button, false);
        }
    });

    form.addEventListener("reset", event => {
        event.preventDefault();
        if (savedData) populate(savedData);
        App.showError(document.getElementById("config-errors"), "");
    });

    window.addEventListener("beforeunload", event => {
        if (document.getElementById("unsaved-indicator").hidden) return;
        event.preventDefault();
        event.returnValue = "";
    });

    load();
})();
