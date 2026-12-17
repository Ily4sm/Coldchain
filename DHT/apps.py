from django.apps import AppConfig


class DhtConfig(AppConfig):
    name = "DHT"
    verbose_name = "Cold Chain Monitoring"

    def ready(self):
        from . import signals  # noqa: F401
