from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from .permissions import is_administrator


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
