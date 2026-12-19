import base64
from pathlib import Path

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from py_vapid import Vapid02


class Command(BaseCommand):
    help = "Génère une paire de clés VAPID pour les alertes Web Push (PWA)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=str(Path(settings.BASE_DIR) / "vapid_private.pem"),
            help="Chemin du fichier PEM de clé privée (ignoré par git).",
        )
        parser.add_argument(
            "--force", action="store_true", help="Écrase une clé privée existante."
        )

    def handle(self, *args, **options):
        output = Path(options["output"])
        if output.exists() and not options["force"]:
            raise CommandError(
                f"{output} existe déjà. Utilisez --force pour le remplacer (les abonnements existants deviendront invalides)."
            )
        vapid = Vapid02()
        vapid.generate_keys()
        private_pem = vapid.private_pem()
        if isinstance(private_pem, str):
            private_pem = private_pem.encode()
        public_raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        public_key = base64.urlsafe_b64encode(public_raw).rstrip(b"=").decode("ascii")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(private_pem)

        self.stdout.write(self.style.SUCCESS(f"Clé privée VAPID enregistrée : {output}"))
        self.stdout.write("")
        self.stdout.write("Définissez ces variables puis redémarrez Django :")
        self.stdout.write('  $env:ALERTS_PROVIDER = "webpush"')
        self.stdout.write(f'  $env:WEBPUSH_VAPID_PRIVATE_KEY_FILE = "{output.name}"')
        self.stdout.write(f'  $env:WEBPUSH_VAPID_PUBLIC_KEY = "{public_key}"')
        self.stdout.write('  $env:WEBPUSH_VAPID_SUBJECT = "mailto:admin@example.com"')
        self.stdout.write("")
        self.stdout.write("Ne commitez jamais la clé privée et ne la communiquez pas aux navigateurs.")
