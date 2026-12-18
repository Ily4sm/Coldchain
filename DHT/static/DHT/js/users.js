(function () {
    "use strict";
    const dialog = document.getElementById("user-dialog");
    const form = document.getElementById("user-form");
    let users = [];

    function updateRoleFields() {
        const technician = document.getElementById("user-role").value === "technician";
        document.getElementById("level-group").hidden = !technician;
        document.getElementById("phone-group").hidden = !technician;
        document.getElementById("user-level").required = technician;
        document.getElementById("user-phone").required = technician;
    }

    function openDialog(user) {
        form.reset();
        App.showError(document.getElementById("user-form-errors"), "");
        document.getElementById("user-id").value = user ? user.id : "";
        document.getElementById("user-dialog-title").textContent = user ? `Modifier ${user.username}` : "Créer un compte";
        document.getElementById("save-user").textContent = user ? "Enregistrer les modifications" : "Créer le compte";
        document.getElementById("password-optional").textContent = user ? "(laisser vide pour conserver l'actuel)" : "*";
        document.getElementById("user-password").required = !user;
        document.getElementById("user-password").value = "";
        document.getElementById("user-first-name").value = user ? user.first_name : "";
        document.getElementById("user-last-name").value = user ? user.last_name : "";
        document.getElementById("user-username").value = user ? user.username : "";
        document.getElementById("user-email").value = user ? user.email : "";
        document.getElementById("user-role").value = user ? user.role : "technician";
        document.getElementById("user-level").value = user && user.technician_level ? user.technician_level : "3";
        document.getElementById("user-phone").value = user ? user.phone_number : "";
        document.getElementById("user-active").checked = user ? user.is_active : true;
        updateRoleFields();
        dialog.showModal();
    }

    function roleLabel(user) {
        if (user.role === "technician") return `Technicien${user.technician_level ? ` · Niveau ${user.technician_level}` : ""}`;
        return user.role === "administrator" ? "Administrateur" : "Lecture seule";
    }

    async function loadUsers() {
        const rows = document.getElementById("user-rows");
        rows.innerHTML = '<tr><td colspan="7" class="loading-cell"><span class="spinner"></span>Chargement des utilisateurs…</td></tr>';
        try {
            const response = await App.api("/api/users/");
            users = response.data;
            document.getElementById("user-count").textContent = `${users.length} compte${users.length === 1 ? "" : "s"}`;
            rows.innerHTML = users.length ? users.map(user => `<tr>
                <td><strong>${App.escapeHtml(`${user.first_name} ${user.last_name}`.trim() || user.username)}</strong><br><span class="muted">${App.escapeHtml(user.username)}${user.email ? ` · ${App.escapeHtml(user.email)}` : ""}</span></td>
                <td>${App.escapeHtml(roleLabel(user).split(" · ")[0])}</td><td>${user.technician_level ? `Niveau ${user.technician_level}` : "—"}</td>
                <td>${App.escapeHtml(user.phone_number || "—")}</td><td>${App.badge(user.is_active ? "normal" : "stopped", user.is_active ? "Actif" : "Inactif")}</td>
                <td>${App.escapeHtml(App.formatDate(user.date_joined))}</td><td><button class="button button-secondary button-small edit-user" data-user-id="${user.id}">Modifier</button></td>
            </tr>`).join("") : '<tr><td colspan="7" class="empty-state">Aucun compte trouvé.</td></tr>';
            App.showError(document.getElementById("users-error"), "");
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="7" class="empty-state">Impossible de charger les comptes utilisateurs.</td></tr>';
            App.showError(document.getElementById("users-error"), App.formatErrors(error.data));
        }
    }

    document.getElementById("new-user").addEventListener("click", () => openDialog(null));
    document.getElementById("user-role").addEventListener("change", updateRoleFields);
    document.getElementById("user-rows").addEventListener("click", event => {
        const button = event.target.closest(".edit-user");
        if (!button) return;
        const user = users.find(item => item.id === Number(button.dataset.userId));
        if (user) openDialog(user);
    });
    dialog.querySelectorAll(".dialog-close").forEach(button => button.addEventListener("click", () => dialog.close()));

    form.addEventListener("submit", async event => {
        event.preventDefault();
        App.showError(document.getElementById("user-form-errors"), "");
        if (!form.reportValidity()) return;
        const id = document.getElementById("user-id").value;
        const role = document.getElementById("user-role").value;
        const password = document.getElementById("user-password").value;
        const body = {
            first_name: document.getElementById("user-first-name").value.trim(),
            last_name: document.getElementById("user-last-name").value.trim(),
            username: document.getElementById("user-username").value.trim(),
            email: document.getElementById("user-email").value.trim(),
            role,
            technician_level: role === "technician" ? Number(document.getElementById("user-level").value) : null,
            phone_number: role === "technician" ? document.getElementById("user-phone").value.trim() : "",
            is_active: document.getElementById("user-active").checked
        };
        if (password) body.password = password;
        const button = document.getElementById("save-user");
        App.setLoading(button, true, "Enregistrement…");
        try {
            await App.api(id ? `/api/users/${id}/` : "/api/users/", { method: id ? "PATCH" : "POST", body });
            dialog.close();
            App.toast(id ? "Compte modifié et événement d'audit créé." : "Compte créé et événement d'audit créé.");
            await loadUsers();
        } catch (error) {
            App.showError(document.getElementById("user-form-errors"), App.formatErrors(error.data));
        } finally {
            App.setLoading(button, false);
        }
    });
    loadUsers();
})();
