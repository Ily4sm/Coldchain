
const API_URL = "/list/";

function timeAgo(dateString) {
    const date = new Date(dateString);
    const now = new Date();

    const seconds = Math.floor((now - date) / 1000);

    if (isNaN(seconds)) return "Date inconnue";
    if (seconds < 60) return "À l'instant";

    const minutes = Math.floor(seconds / 60);

    if (minutes < 60) {
        return `Il y a ${minutes} minute(s)`;
    }

    const hours = Math.floor(minutes / 60);

    if (hours < 24) {
        return `Il y a ${hours} heure(s)`;
    }

    const days = Math.floor(hours / 24);
    return `Il y a ${days} jour(s)`;
}

async function updateDashboard() {
    const errorMessage = document.getElementById("error-message");

    try {
        const response = await fetch(API_URL);

        if (!response.ok) {
            throw new Error("Erreur lors de la récupération des données");
        }

        const result = await response.json();

        const measurements = result.data;

        if (!measurements || measurements.length === 0) {
            errorMessage.textContent = "Aucune mesure disponible.";
            return;
        }

        // Trier les mesures de la plus récente à la plus ancienne
        measurements.sort((a, b) =>
            new Date(b.date) - new Date(a.date)
        );

        // Récupérer la dernière mesure
        const latest = measurements[0];

        // Afficher la température
        document.getElementById("temperature").textContent =
            latest.temperature;

        document.getElementById("temperature-time").textContent =
            timeAgo(latest.date);

        // Afficher l'humidité
        document.getElementById("humidity").textContent =
            latest.humidity;

        document.getElementById("humidity-time").textContent =
            timeAgo(latest.date);

        errorMessage.textContent = "";

    } catch (error) {
        console.error(error);
        errorMessage.textContent =
            "Impossible de récupérer les données du serveur.";
    }
}

// Première récupération
updateDashboard();

// Actualisation automatique toutes les 10 secondes
setInterval(updateDashboard, 10000);