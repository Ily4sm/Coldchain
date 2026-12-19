(function () {
    "use strict";

    const POLL_MS = 12000;
    const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    const sessionAcknowledged = new Set();
    let latestStatus = null;
    let audioContext = null;
    let sirenNodes = null;
    let activeSirenKey = null;
    let displayedAlert = null;
    let previousFocus = null;

    function get(id) { return document.getElementById(id); }

    function errorMessage(error) {
        if (error && error.data) return App.formatErrors(error.data);
        return (error && error.message) || "L'action n'a pas pu aboutir.";
    }

    function feedback(message, type = "info") {
        const element = get("push-panel-feedback");
        if (!element) return;
        App.showNotice(element, message, type);
    }

    function ackKey(alert) {
        return `coldchain-siren-ack-${alert.id}-${alert.current_level}`;
    }

    function isAcknowledged(alert) {
        const key = ackKey(alert);
        if (sessionAcknowledged.has(key)) return true;
        try {
            return window.localStorage.getItem(key) === "1";
        } catch (error) {
            return false;
        }
    }

    function acknowledge(alert) {
        const key = ackKey(alert);
        sessionAcknowledged.add(key);
        try {
            window.localStorage.setItem(key, "1");
        } catch (error) {
            // Private mode: only acknowledge for this page lifetime.
        }
        hideEmergency();
    }

    function urlBase64ToUint8Array(base64String) {
        const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
        const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
        const raw = window.atob(base64);
        const output = new Uint8Array(raw.length);
        for (let index = 0; index < raw.length; index += 1) output[index] = raw.charCodeAt(index);
        return output;
    }

    function sameKey(buffer, expected) {
        if (!buffer) return false;
        const actual = new Uint8Array(buffer);
        if (actual.length !== expected.length) return false;
        for (let index = 0; index < actual.length; index += 1) {
            if (actual[index] !== expected[index]) return false;
        }
        return true;
    }

    async function registerServiceWorker() {
        if (!("serviceWorker" in navigator)) return null;
        try {
            return await navigator.serviceWorker.register("/service-worker.js", { scope: "/" });
        } catch (error) {
            feedback("Service worker indisponible. Web Push exige HTTPS ou http://localhost.", "warning");
            return null;
        }
    }

    function ensureAudio() {
        if (!audioContext) {
            const Context = window.AudioContext || window.webkitAudioContext;
            if (Context) audioContext = new Context();
        }
        return audioContext;
    }

    function stopSiren() {
        if (!sirenNodes || !audioContext) {
            sirenNodes = null;
            activeSirenKey = null;
            return;
        }
        try {
            const now = audioContext.currentTime;
            sirenNodes.gain.gain.cancelScheduledValues(now);
            sirenNodes.gain.gain.setTargetAtTime(0.0001, now, 0.05);
            sirenNodes.oscillator.stop(now + 0.25);
            sirenNodes.lfo.stop(now + 0.25);
        } catch (error) {
            // Already stopped.
        }
        sirenNodes = null;
        activeSirenKey = null;
    }

    function startSiren(alert) {
        const key = ackKey(alert);
        if (activeSirenKey === key && sirenNodes) return;
        stopSiren();
        const context = ensureAudio();
        const hint = get("emergency-audio-hint");
        if (!context) {
            if (hint) hint.textContent = "Ce navigateur ne permet pas de jouer la sirène ; la notification système reste disponible.";
            return;
        }
        activeSirenKey = key;
        if (context.state === "suspended") {
            context.resume().catch(() => {});
        }
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        const lfo = context.createOscillator();
        const lfoGain = context.createGain();
        oscillator.type = "sawtooth";
        oscillator.frequency.value = 760;
        lfo.type = "sine";
        lfo.frequency.value = 0.65;
        lfoGain.gain.value = 260;
        lfo.connect(lfoGain);
        lfoGain.connect(oscillator.frequency);
        oscillator.connect(gain);
        gain.connect(context.destination);
        gain.gain.value = 0.0001;
        oscillator.start();
        lfo.start();
        gain.gain.exponentialRampToValueAtTime(0.16, context.currentTime + 0.15);
        sirenNodes = { oscillator, lfo, gain };
        if (hint) {
            hint.textContent = context.state === "running"
                ? "Sirène active. Acquittez pour la couper."
                : "Le son est bloqué tant qu'aucune interaction n'a eu lieu sur la page : cliquez n'importe où pour activer la sirène.";
        }
    }

    function showEmergency(alert) {
        const overlay = get("emergency-overlay");
        if (!overlay) return;
        if (overlay.hidden) previousFocus = document.activeElement;
        displayedAlert = alert;
        const details = get("emergency-details");
        if (details) {
            details.textContent = `Alerte n° ${alert.id} · Niveau ${alert.current_level} · Compteur T = ${alert.counter} · ${App.statusLabels[alert.anomaly_type] || alert.anomaly_type}. Vérifiez immédiatement le réfrigérateur et consultez les alertes.`;
        }
        const link = get("emergency-link");
        if (link) link.href = `/alerts/?alert=${encodeURIComponent(alert.id)}`;
        const layout = document.querySelector(".app-layout");
        if (layout) layout.setAttribute("inert", "");
        overlay.hidden = false;
        document.body.classList.add("emergency-open");
        const acknowledgeButton = get("emergency-ack");
        if (acknowledgeButton && typeof acknowledgeButton.focus === "function") {
            acknowledgeButton.focus({ preventScroll: true });
        }
        startSiren(alert);
    }

    function hideEmergency() {
        const overlay = get("emergency-overlay");
        if (overlay) overlay.hidden = true;
        document.body.classList.remove("emergency-open");
        const layout = document.querySelector(".app-layout");
        if (layout) layout.removeAttribute("inert");
        stopSiren();
        displayedAlert = null;
        if (previousFocus && previousFocus !== document.body && document.contains(previousFocus) && typeof previousFocus.focus === "function") {
            try {
                previousFocus.focus({ preventScroll: true });
            } catch (error) {
                // Focus restoration is best-effort.
            }
        }
        previousFocus = null;
    }

    function evaluateAlerts(alerts) {
        const pending = (alerts || [])
            .slice()
            .sort((left, right) => left.current_level - right.current_level || right.id - left.id)
            .find(alert => !isAcknowledged(alert));
        if (!pending) {
            hideEmergency();
            return;
        }
        if (displayedAlert && displayedAlert.id === pending.id && displayedAlert.current_level === pending.current_level) {
            return;
        }
        showEmergency(pending);
    }

    function renderPanel(status) {
        const badge = get("push-panel-badge");
        const statusText = get("push-panel-status");
        const enableButton = get("enable-push");
        const testButton = get("test-push");
        const disableButton = get("disable-push");
        if (!badge || !statusText) return;

        let tone = "warning";
        let icon = "fa-bell-slash";
        let label = "Push désactivées";
        if (status.mode === "webpush" && status.enabled) {
            tone = "normal";
            icon = "fa-circle-check";
            label = "Web Push actif";
        } else if (status.mode === "simulation") {
            tone = "warning";
            icon = "fa-flask";
            label = "Simulation";
        } else if (status.mode === "webpush" && !status.configured) {
            tone = "danger";
            icon = "fa-triangle-exclamation";
            label = "Clés VAPID manquantes";
        }
        badge.className = `status-badge ${tone}`;
        badge.innerHTML = `<i class="fa-solid ${icon}" aria-hidden="true"></i>${App.escapeHtml(label)}`;

        const count = status.subscription_count || 0;
        const modeText = {
            disabled: "ALERTS_PROVIDER=disabled : aucune notification réelle n'est envoyée.",
            simulation: "Mode simulation : aucun envoi réel, les tentatives sont tracées comme simulées.",
            webpush: status.enabled
                ? "Web Push (VAPID) prêt à envoyer les alertes."
                : "Mode webpush sélectionné mais les clés VAPID sont incomplètes."
        }[status.mode] || `Fournisseur : ${status.mode}`;
        let browserText;
        if (!supported) {
            browserText = "Ce navigateur ne prend pas en charge le service worker et Web Push.";
        } else if (!window.isSecureContext) {
            browserText = "Contexte non sécurisé : ouvrez ColdChain en HTTPS ou sur http://localhost.";
        } else if (Notification.permission === "denied") {
            browserText = "Notifications bloquées dans les réglages du navigateur pour ce site.";
        } else if (Notification.permission === "granted") {
            browserText = "Permission de notification accordée.";
        } else {
            browserText = "Permission de notification non encore demandée.";
        }
        statusText.textContent = `${modeText} ${count} appareil${count === 1 ? "" : "s"} abonné${count === 1 ? "" : "s"} sur ce compte. ${browserText}`;

        if (enableButton) enableButton.disabled = !supported;
        if (testButton) testButton.disabled = !(supported && count > 0 && status.mode !== "disabled");
        if (disableButton) disableButton.disabled = !(supported && count > 0);
    }

    async function refreshStatus(silent = true) {
        try {
            const status = await App.api("/api/push/status/");
            latestStatus = status;
            renderPanel(status);
            evaluateAlerts(status.active_alerts || []);
            return status;
        } catch (error) {
            if (!latestStatus) {
                const statusText = get("push-panel-status");
                if (statusText) statusText.textContent = "Impossible de vérifier l'état des alertes push pour le moment.";
            }
            if (!silent) feedback(errorMessage(error), "danger");
            return null;
        }
    }

    async function enablePush() {
        if (!supported) throw new Error("Ce navigateur ne prend pas en charge Web Push.");
        if (!window.isSecureContext) throw new Error("Web Push nécessite HTTPS, ou http://localhost en développement.");
        const status = await App.api("/api/push/status/");
        if (!status.vapid_public_key) {
            throw new Error("Clé publique VAPID non configurée sur le serveur. Générez les clés VAPID puis redémarrez Django.");
        }
        const registration = await registerServiceWorker();
        if (!registration) throw new Error("Service worker indisponible : Web Push nécessite HTTPS ou http://localhost.");
        const permission = await Notification.requestPermission();
        if (permission !== "granted") {
            throw new Error("Permission de notification refusée. Autorisez les notifications dans les réglages du navigateur.");
        }
        const serverKey = urlBase64ToUint8Array(status.vapid_public_key);
        let subscription = await registration.pushManager.getSubscription();
        if (subscription && !sameKey(subscription.options && subscription.options.applicationServerKey, serverKey)) {
            await subscription.unsubscribe();
            subscription = null;
        }
        if (!subscription) {
            subscription = await registration.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: serverKey
            });
        }
        const json = subscription.toJSON();
        await App.api("/api/push/subscribe/", {
            method: "POST",
            body: { endpoint: json.endpoint, p256dh: json.keys.p256dh, auth: json.keys.auth }
        });
        ensureAudio();
        if (audioContext && audioContext.state === "suspended") audioContext.resume().catch(() => {});
        await refreshStatus(false);
    }

    async function disablePush() {
        if (!supported) throw new Error("Ce navigateur ne prend pas en charge Web Push.");
        const registration = await navigator.serviceWorker.getRegistration("/");
        const subscription = registration ? await registration.pushManager.getSubscription() : null;
        if (!subscription) {
            throw new Error("Aucun abonnement push actif n'a été trouvé sur cet appareil.");
        }
        await App.api("/api/push/unsubscribe/", {
            method: "POST",
            body: { endpoint: subscription.endpoint }
        });
        await subscription.unsubscribe();
        await refreshStatus(false);
    }

    async function testPush() {
        const result = await App.api("/api/push/test/", { method: "POST", body: {} });
        const bits = [];
        if (result.sent) bits.push(`${result.sent} envoyée(s)`);
        if (result.simulated) bits.push(`${result.simulated} simulée(s)`);
        if (result.failed) bits.push(`${result.failed} en échec`);
        return `Test push : ${bits.join(", ") || "aucun résultat"}. L'affichage sur l'appareil n'est pas confirmé par le navigateur.`;
    }

    function setButtonBusy(button, busy, label) {
        App.setLoading(button, busy, label);
        if (!busy && latestStatus) renderPanel(latestStatus);
    }

    function unlockSiren() {
        const context = ensureAudio();
        if (!context) return;
        const resume = context.state === "suspended" ? context.resume() : Promise.resolve();
        resume.then(() => {
            if (context.state === "running" && displayedAlert) {
                const hint = get("emergency-audio-hint");
                if (hint && activeSirenKey === ackKey(displayedAlert)) {
                    hint.textContent = "Sirène active. Acquittez pour la couper.";
                }
            }
        }).catch(() => {});
    }

    function onFirstGesture() {
        unlockSiren();
    }

    function bindButtons() {
        const enableButton = get("enable-push");
        const testButton = get("test-push");
        const disableButton = get("disable-push");
        const ackButton = get("emergency-ack");
        if (enableButton) {
            enableButton.addEventListener("click", async () => {
                setButtonBusy(enableButton, true, "Activation…");
                try {
                    await enablePush();
                    feedback("Appareil abonné aux alertes push. Les prochains seuils d'escalade seront notifiés.", "success");
                } catch (error) {
                    feedback(errorMessage(error), "danger");
                } finally {
                    setButtonBusy(enableButton, false);
                }
            });
        }
        if (testButton) {
            testButton.addEventListener("click", async () => {
                setButtonBusy(testButton, true, "Envoi du test…");
                try {
                    const message = await testPush();
                    feedback(message, "info");
                } catch (error) {
                    feedback(errorMessage(error), "danger");
                } finally {
                    setButtonBusy(testButton, false);
                }
            });
        }
        if (disableButton) {
            disableButton.addEventListener("click", async () => {
                setButtonBusy(disableButton, true, "Désactivation…");
                try {
                    await disablePush();
                    feedback("Cet appareil n'est plus abonné aux alertes push.", "success");
                } catch (error) {
                    feedback(errorMessage(error), "danger");
                } finally {
                    setButtonBusy(disableButton, false);
                }
            });
        }
        if (ackButton) {
            ackButton.addEventListener("click", () => {
                if (displayedAlert) acknowledge(displayedAlert);
                else hideEmergency();
            });
        }
        document.addEventListener("pointerdown", onFirstGesture, { capture: true, passive: true });
        document.addEventListener("keydown", onFirstGesture, { capture: true });
    }

    async function init() {
        bindButtons();
        if (supported) await registerServiceWorker();
        await refreshStatus(true);
        window.setInterval(() => {
            if (!document.hidden) refreshStatus(true);
        }, POLL_MS);
    }

    init();
})();
