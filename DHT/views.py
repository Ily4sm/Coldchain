from pathlib import Path
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.http import require_GET

from .permissions import is_administrator


@require_GET
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})


def administrator_required(view_function):
    @login_required
    @wraps(view_function)
    def wrapper(request, *args, **kwargs):
        if not is_administrator(request.user):
            raise PermissionDenied("L'accès administrateur est requis.")
        return view_function(request, *args, **kwargs)
    return wrapper


class ColdChainLoginView(LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Connexion"
        return context


@login_required
def dashboard(request):
    return render(request, "DHT/dashboard.html")


@require_GET
def manifest(request):
    payload = {
        "name": "ColdChain — Surveillance de la chaîne du froid",
        "short_name": "ColdChain",
        "description": "Surveillance en temps réel d'un réfrigérateur de laboratoire et alertes d'urgence.",
        "lang": "fr",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#0c233a",
        "theme_color": "#0c233a",
        "icons": [
            {
                "src": static("DHT/images/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": static("DHT/images/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    response = JsonResponse(payload, content_type="application/manifest+json")
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def service_worker(request):
    path = Path(settings.BASE_DIR) / "DHT" / "static" / "DHT" / "js" / "service-worker.js"
    response = HttpResponse(
        path.read_text(encoding="utf-8"), content_type="application/javascript; charset=utf-8"
    )
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


@login_required
def history(request):
    return render(request, "DHT/history.html")


@login_required
def alerts(request):
    return render(request, "DHT/alerts.html")


@administrator_required
def configuration(request):
    return render(request, "DHT/configuration.html")


@administrator_required
def users(request):
    return render(request, "DHT/users.html")


@administrator_required
def audit(request):
    return render(request, "DHT/audit.html")
