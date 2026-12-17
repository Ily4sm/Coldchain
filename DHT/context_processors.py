from .permissions import can_stop_alerts, get_profile, is_administrator


def navigation(request):
    if not request.user.is_authenticated:
        return {}
    profile = get_profile(request.user)
    role_labels = {
        "administrator": "Administrateur",
        "technician": "Technicien",
        "viewer": "Lecture seule",
    }
    return {
        "is_administrator": is_administrator(request.user),
        "can_manage_alerts": can_stop_alerts(request.user),
        "role_label": role_labels.get(profile.role, profile.role),
        "technician_level": profile.technician_level if profile.role == "technician" else None,
    }
