(function () {
    "use strict";
    const dialog = document.getElementById("user-dialog");
    const form = document.getElementById("user-form");
    let users = [];

    function updateRoleFields() {
        const technician = document.getElementById("user-role").value === "technician";
        document.getElementById("level-group").hidden = !technician;
        document.getElementById("user-level").required = technician;
    }

    function pushDevicesCell(user) {
        const count = user.push_subscriptions_count || 0;
        if (!count) return '<span class="muted">Aucun appareil</span>';
        return `<strong>${count}</strong> appareil${count === 1 ? "" : "s"} abonné${count === 1 ? "" : "s"}`;
    }

    function roleLabel(user) {
        if (user.role === "technician") return "Technicien";
        return user.role === "administrator" ? "Administrateur" : "Lecture seule";
    }

    function openDialog(user) {
        form.reset();
        App.showError(document.getElementById("user-form-errors"), "");
        document.getElementById("user-id").value = user ? user.id : "";
        document.getElementById("user-dialog-title").textContent = user ? `Modifier ${user.username}` : "Créer un compte";
        document.querySelector("#save-user span").textContent = user ? "Enregistrer les modifications" : "Créer le compte";
        document.getElementById("password-optional").textContent = user ? "(laisser vide pour conserver l'actuel)" : "*";
        document.getElementById("user-password").required = !user;
        document.getElementById("user-password").value = "";
        document.getElementById("user-first-name").value = user ? user.first_name : "";
        document.getElementById("user-last-name").value = user ? user.last_name : "";
        document.getElementById("user-username").value = user ? user.username : "";
        document.getElementById("user-email").value = user ? user.email : "";
        document.getElementById("user-role").value = user ? user.role : "technician";
        document.getElementById("user-level").value = user && user.technician_level ? user.technician_level : "3";
        document.getElementById("user-active").checked = user ? user.is_active : true;
        updateRoleFields();
        dialog.showModal();
        document.getElementById("user-first-name").focus();
    }

    async function loadUsers() {
        const rows = document.getElementById("user-rows");
        rows.innerHTML = '<tr><td colspan="6" class="loading-cell"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>Chargement des utilisateurs…</td></tr>';
        try {
            const response = await App.api("/api/users/");
            users = response.data;
            document.getElementById("user-count").textContent = `${users.length} compte${users.length === 1 ? "" : "s"}`;
            rows.innerHTML = users.length ? users.map(user => `<tr>
                <td><strong>${App.escapeHtml(`${user.first_name} ${user.last_name}`.trim() || user.username)}</strong><br><span class="muted">${App.escapeHtml(user.username)}${user.email ? ` · ${App.escapeHtml(user.email)}` : ""}</span></td>
                <td>${App.badge(user.role, roleLabel(user))}${user.technician_level ? `<br><span class="muted small-role-level">Niveau ${user.technician_level}</span>` : ""}</td>
                <td>${pushDevicesCell(user)}</td><td>${App.badge(user.is_active ? "normal" : "stopped", user.is_active ? "Actif" : "Inactif")}</td>
                <td class="col-secondary">${App.escapeHtml(App.formatDate(user.date_joined))}</td><td><button class="button button-secondary button-small edit-user" data-user-id="${user.id}"><i class="fa-solid fa-pen" aria-hidden="true"></i>Modifier</button></td>
            </tr>`).join("") : '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-users-slash" aria-hidden="true"></i><strong>Aucun compte trouvé</strong>Créez un premier compte pour accéder à la surveillance.</td></tr>';
            App.showError(document.getElementById("users-error"), "");
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="6" class="empty-state"><i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>Impossible de charger les comptes utilisateurs.</td></tr>';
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
    App.closeOnBackdrop(dialog);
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
