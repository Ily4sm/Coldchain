# ColdChain — Guide d'exécution

Application de surveillance d'un réfrigérateur de laboratoire : **Django + Django REST Framework +
SQLite + ESP8266/DHT11**. L'interface est en français, sans étape de build frontend, et embarque
Font Awesome localement (aucun CDN). Les alertes d'urgence utilisent une **PWA + Web Push (VAPID)
gratuite** : aucun compte payant, aucun SMS, aucun appel téléphonique, aucun bot Telegram.

Toutes les commandes ci-dessous sont pour **Windows PowerShell**, depuis la racine du projet.

## 1. Prérequis

- Python **3.12** (`python --version`)
- Aucun compte externe ni connexion Internet requis pour l'interface
- Pour les notifications push réelles : un navigateur compatible Web Push, un service push gratuit
  (fourni par le navigateur) et un accès en **HTTPS** ou via `http://localhost`
- Facultatif : ESP8266 + DHT11 pour les mesures en direct

## 2. Installation initiale

```powershell
# Créer l'environnement virtuel (à ignorer si .venv existe déjà)
python -m venv .venv

# Installer les dépendances (Django, DRF, pywebpush)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Appliquer les migrations
.\.venv\Scripts\python.exe manage.py migrate
```

`db.sqlite3` est fourni avec des données de démonstration et le compte ci-dessous.

## 3. Variables d'environnement

Le fichier `.env` n'est **pas** chargé automatiquement ; `.env.example` sert de référence. Définissez
les variables dans la même fenêtre PowerShell avant de démarrer Django :

```powershell
$env:DJANGO_DEBUG = "True"
$env:DJANGO_SECRET_KEY = "local-dev-secret-change-me"
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,192.168.1.106"   # ajoutez l'IP LAN du PC pour l'ESP8266
$env:ALERTS_PROVIDER = "disabled"                                 # disabled, simulation ou webpush

# Réutilisez la clé dispositif du firmware (lue depuis secrets.h) :
$secretText = Get-Content 'coldchain_ino_20261217201555\secrets.h' -Raw
$env:DEVICE_API_KEY = [regex]::Match($secretText, 'DEVICE_API_KEY\s*=\s*"([^"]+)"').Groups[1].Value
```

| Variable | Valeur locale / rôle |
|---|---|
| `DJANGO_DEBUG` | `True` en développement |
| `DJANGO_SECRET_KEY` | Chaîne aléatoire longue pour un usage local |
| `DJANGO_ALLOWED_HOSTS` | Hôtes/IP séparés par des virgules ; inclure l'IP LAN du PC utilisée par l'ESP8266 |
| `DEVICE_API_KEY` | Doit correspondre à `DEVICE_API_KEY` dans `coldchain_ino_20261217201555\secrets.h` |
| `ALERTS_PROVIDER` | `disabled` (défaut), `simulation` ou `webpush` |
| `WEBPUSH_VAPID_PUBLIC_KEY` | Clé publique VAPID imprimée par `generate_vapid_keys` |
| `WEBPUSH_VAPID_PRIVATE_KEY_FILE` | Chemin du fichier PEM privé, ex. `vapid_private.pem` (relatif à la racine) |
| `WEBPUSH_VAPID_PRIVATE_KEY` | Alternative : contenu PEM privé directement en variable d'environnement |
| `WEBPUSH_VAPID_SUBJECT` | Identité de contact VAPID : `mailto:...` ou URL `https://...` |
| `WEBPUSH_TTL_SECONDS` | Durée de rétention d'une notification non remise par le service push (défaut `3600`) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Facultatif, ex. `https://192.168.1.106:8443` |
| `DB_ENGINE` / `SQLITE_PATH` | Facultatif ; SQLite (`db.sqlite3`) par défaut |

Ne commitez jamais la clé privée VAPID : `vapid_private.pem` est ignoré par Git.

## 4. Démarrer l'application

```powershell
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Ouvrir : <http://localhost:8000/login/> — arrêter avec `Ctrl+C`.
`0.0.0.0:8000` permet à l'ESP8266 de joindre le PC sur le réseau local.
Redémarrez le serveur après avoir modifié une variable d'environnement ou du code Python.

### Identifiants de démonstration locaux

| Champ | Valeur |
|---|---|
| Nom d'utilisateur | `_hardware_admin` |
| Mot de passe | `ColdChain!2026` |
| Rôle | Administrateur (superutilisateur) |

Créer un autre administrateur :

```powershell
.\.venv\Scripts\python.exe manage.py createsuperuser
```

Un superutilisateur reçoit automatiquement le rôle Administrateur. Les autres comptes créés sont en
lecture seule tant qu'un administrateur ne leur attribue pas de rôle dans **Gestion des utilisateurs**.

## 5. Connecter l'ESP8266 + DHT11 (facultatif)

- Firmware : `coldchain_ino_20261217201555\coldchain_ino_20261217201555.ino` (câblage et
  programmation dans `coldchain_ino_20261217201555\README.md`).
- `secrets.h` (ignoré par Git) doit contenir le SSID/mot de passe Wi-Fi et un `DEVICE_API_KEY` égal
  au `DEVICE_API_KEY` du serveur. Copiez `secrets.h.example` s'il est absent.
- Dans le `.ino`, `SERVER_BASE_URL` pointe vers l'URL HTTPS du déploiement PythonAnywhere :
  `https://ily4s.pythonanywhere.com`. Le firmware utilise `WiFiClientSecure` et `setInsecure()`
  pour la démonstration ; pour une utilisation réelle, chargez le certificat du serveur.
- Moniteur série : **115200 bauds**. La carte envoie ses mesures sur `/post/` et récupère l'intervalle
  de mesure depuis `/device/config/`.
- Après modification de l'intervalle dans **Configuration**, la carte l'applique automatiquement.

Simuler une mesure sans matériel :

```powershell
$headers = @{ "X-Device-Key" = $env:DEVICE_API_KEY; "Content-Type" = "application/json" }
$body = @{ temperature = 5.5; humidity = 55; reading_id = "demo-0001" } | ConvertTo-Json
Invoke-RestMethod -Uri "http://127.0.0.1:8000/post/" -Method Post -Headers $headers -Body $body
```

## 6. Alertes gratuites : PWA + Web Push (VAPID)

Le serveur n'utilise **ni Twilio, ni Telegram, ni Firebase** : seules les notifications Web Push
standard (norme W3C, chiffrées de bout en bout par le service push du navigateur) sont envoyées, avec
`pywebpush` et des clés VAPID que vous générez vous-même.

### 6.1 Générer les clés VAPID

```powershell
.\.venv\Scripts\python.exe manage.py generate_vapid_keys
```

La commande écrit `vapid_private.pem` (ignoré par Git) et affiche la clé publique ainsi que les
variables à définir. Exemple de configuration réelle :

```powershell
$env:ALERTS_PROVIDER = "webpush"
$env:WEBPUSH_VAPID_PUBLIC_KEY = "<clé publique affichée par la commande>"
$env:WEBPUSH_VAPID_PRIVATE_KEY_FILE = "vapid_private.pem"
$env:WEBPUSH_VAPID_SUBJECT = "mailto:admin@example.com"
```

Ne régénérez pas les clés sans nécessité (`--force` invalide les abonnements existants). Sans fichier
privé lisible ou sans clé publique, le mode `webpush` échoue proprement sans envoi réseau.

### 6.2 Modes de `ALERTS_PROVIDER`

| Mode | Comportement |
|---|---|
| `disabled` (défaut) | Les alertes et escalades sont enregistrées, aucune notification réelle n'est envoyée. |
| `simulation` | Les tentatives push sont tracées avec le statut `simulated` ; **aucune requête réseau** n'est faite. |
| `webpush` | Envoi réel via `pywebpush` vers chaque abonnement actif des techniciens concernés. |

Un mode inconnu est refusé explicitement (échec tracé pour les escalades, erreur 400 pour un test).

### 6.3 HTTPS obligatoire (ou `localhost` en développement)

Service worker, PWA et Web Push exigent un **contexte sécurisé** :

- sur le PC : `http://localhost:8000` (ou `http://127.0.0.1:8000`) fonctionne pour le développement ;
- sur un téléphone via l'IP LAN, `http://192.168.1.106:8000` **ne suffit pas** : il faut servir
  ColdChain en **HTTPS** (certificat reconnu par l'appareil, par exemple via un reverse proxy local
  Caddy/nginx ou un certificat interne de confiance). Aucun service payant n'est nécessaire.
- Le son de la sirène dépend aussi des règles d'autorisation audio du navigateur.

### 6.4 Activer, tester et désactiver un appareil

1. Se connecter au tableau de bord (`/`) sur l'appareil souhaité, en HTTPS ou sur `localhost`.
2. Dans le panneau **Notifications push (PWA)**, cliquer sur **Activer les alertes push**, puis
   autoriser les notifications dans le navigateur. L'abonnement est enregistré côté serveur pour
   l'utilisateur connecté.
3. **Tester la notification** envoie une notification de test vers les appareils actifs du compte et
   inscrit un événement d'audit `push.test`.
4. **Désactiver cet appareil** supprime l'abonnement côté serveur puis dans le navigateur.

Le panneau affiche le mode serveur, le nombre d'appareils abonnés sur le compte, l'état de la
permission du navigateur et le test éventuel. Un abonnement est lié à un utilisateur et à un
navigateur/appareil ; un technicien peut en avoir plusieurs.

### 6.5 Comportement des escalades et traçabilité

- À chaque événement d'escalade (T=4 → niveau 3, T=7 → niveau 2, T=10 → niveau 1, puis toutes les
  3 mesures anormales pour le niveau 1), le serveur cible uniquement les **techniciens actifs du
  niveau concerné** ayant au moins un abonnement actif.
- Si personne n'est abonné à ce niveau, rien n'est envoyé et aucune tentative n'est créée : le push
  reste optionnel et silencieux.
- Chaque tentative est enregistrée dans `PushAttempt` avec un statut explicite :
  `sent` (accepté par le service push), `simulated`, `disabled`, `failed`, ou `pending`.
- `sent` signifie **uniquement que le service push a accepté la requête** (HTTP 2xx). Cela ne prouve
  ni l'affichage sur l'appareil, ni la lecture par le technicien.
- Contrainte d'unicité : une seule tentative par couple (événement d'escalade, abonnement). Rejouer
  le même événement ne renvoie rien.
- **Aucune nouvelle tentative automatique** : en cas de délai réseau ou de réponse incertaine, la
  tentative est marquée `failed` avec un message indiquant que l'aboutissement est incertain.
- Chaque tentative et chaque test créent un événement d'audit (`push.attempt`, `push.test`).
- Le point de terminaison push complet, les clés `p256dh`/`auth` et la clé privée VAPID ne sont jamais
  exposés dans les API, l'interface ou l'audit. L'API et l'interface affichent un libellé masqué
  (hôte + fin tronquée) ; les clés privées ne sont jamais journalisées.
- Les tentatives et le test sont visibles dans **Alertes → Détails** et dans **Journal d'audit**
  (filtres `push.attempt` / `push.test`). La gestion des utilisateurs affiche le nombre d'appareils
  push actifs par compte.

### 6.6 Sirène et superposition d'urgence dans l'application

- Lorsqu'une alerte active n'a pas encore été acquittée sur ce navigateur, ColdChain affiche une
  superposition rouge plein écran et joue une **sirène bouclante** (Web Audio) tant que la page est
  ouverte. Le bouton **Acquitter la sirène** coupe le son localement.
- L'acquittement de la sirène est **stocké uniquement dans le navigateur** (par alerte et par niveau) :
  il ne résout, n'arrête et ne modifie **aucune alerte côté serveur**. Une escalade vers un nouveau
  niveau déclenche à nouveau la sirène.
- Si le navigateur bloque l'audio avant toute interaction, la superposition l'indique et la sirène
  démarre à la première interaction (clic ou touche). Une notification système prioritaire
  (`requireInteraction`, vibration, tag par alerte) est demandée via le service worker ; son
  comportement final dépend du système d'exploitation et du navigateur.
- Sur iPhone, Web Push n'est disponible que pour une PWA ajoutée à l'écran d'accueil (Safari/iOS
  16.4 ou plus récent). Les économiseurs de batterie ou permissions système peuvent retarder ou
  bloquer les notifications : le serveur ne peut pas le garantir.

## 7. Tests et vérifications

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test DHT
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# Santé de l'application et de la base
Invoke-RestMethod http://127.0.0.1:8000/health
```

Les tests utilisent une base temporaire, ne font aucun envoi réseau réel (le service push est
simulé/mocké) et vérifient les modes, l'absence de requête en simulation ou en cas de clés
manquantes, l'idempotence, l'unicité, le masquage des points de terminaison et les API
d'abonnement/test. La suite compte **55 tests**.

## 8. Pages et routes API

| Route | Rôle |
|---|---|
| `/login/` | Connexion (nom d'utilisateur ou e-mail + mot de passe) |
| `/` | Tableau de bord en direct + panneau PWA/Web Push |
| `/alerts/` | Cycles d'alerte, historique d'escalade, tentatives push, arrêt d'alerte |
| `/history/` | Filtres, graphiques, tableau, export CSV |
| `/configuration/` | Plages de température/humidité et intervalle de mesure (admin) |
| `/users/` | Comptes, rôles, niveaux et nombre d'appareils push (admin) |
| `/audit/` | Journal d'audit (admin) |
| `/manifest.webmanifest` | Manifeste PWA local (icônes 192/512, affichage autonome) |
| `/service-worker.js` | Service worker local (réception push, clic sur notification) |
| `/api/push/status/` | Mode, clés publiques VAPID, appareils abonnés masqués, alertes actives |
| `/api/push/subscribe/` | Enregistre ou met à jour l'abonnement du navigateur connecté |
| `/api/push/unsubscribe/` | Supprime l'abonnement de l'utilisateur connecté pour ce point de terminaison |
| `/api/push/test/` | Envoie une notification de test aux appareils actifs du compte |
| `/post/` | Ingestion des mesures de l'appareil (`X-Device-Key`) |
| `/list/` | API d'historique authentifiée d'origine |
| `/device/config/` | Configuration de l'appareil (`X-Device-Key`) |
| `/export/csv/?period=1` | Export CSV ; `period` = `1`, `3`, `6` ou `12` mois |
| `/health` | Vérification : `{"status": "ok", "database": "ok"}` |

## 9. Règles à retenir

- Compteur d'anomalies **T** : T=4 escalade vers le niveau 3, T=7 vers le niveau 2, T=10 vers le
  niveau 1 ; les alertes de niveau 1 se répètent ensuite toutes les 3 mesures anormales. Une mesure
  normale remet T à zéro.
- Une température anormale **de l'air du réfrigérateur pendant plus de 10 heures** crée un événement
  définitif `PRODUCT MUST BE DISCARDED`. Exactement 10 heures ne suffit pas. Il s'agit de la
  température de l'air, pas de la température à cœur du produit.
- Les interruptions de mesures sont signalées et ne sont jamais considérées comme sûres. Arrêter une
  alerte n'arrête ni les mesures ni le suivi de l'exposition.
- Toutes les dates et l'audit sont en UTC ; l'interface est en français.

## 10. Dépannage

- **`DisallowedHost` / 400 sur l'IP LAN** → ajouter cette IP à `DJANGO_ALLOWED_HOSTS` et redémarrer.
- **401 sur `/post/` ou `/device/config/`** → la clé `DEVICE_API_KEY` du serveur diffère de `secrets.h`.
- **Port 8000 déjà utilisé** → arrêter l'autre serveur local ; le firmware pointe désormais
  vers l'URL de production (`https://ily4s.pythonanywhere.com`).
- **Mot de passe administrateur oublié** :
  ```powershell
  .\.venv\Scripts\python.exe manage.py shell -c "from django.contrib.auth import get_user_model; u=get_user_model().objects.get(username='_hardware_admin'); u.set_password('NewPassword!2026'); u.save()"
  ```
- **Aucune mesure matérielle** → vérifier le Wi-Fi, l'IP du PC dans `SERVER_BASE_URL`, le pare-feu et
  que Django écoute sur `0.0.0.0:8000`.
- **Bouton d'activation push refusé / service worker indisponible** → ouvrir l'application en HTTPS
  ou sur `http://localhost` (pas en HTTP simple via l'IP LAN), puis redémarrer le navigateur.
- **« Clé publique VAPID non configurée »** → lancer `manage.py generate_vapid_keys`, définir
  `ALERTS_PROVIDER=webpush`, `WEBPUSH_VAPID_PUBLIC_KEY` et `WEBPUSH_VAPID_PRIVATE_KEY_FILE`, puis
  redémarrer Django.
- **Test push en erreur 400** → vérifier le mode (`disabled` renvoie une erreur), la présence d'au
  moins un appareil abonné et, en mode `webpush`, la présence des clés VAPID.
- **Notification acceptée (`sent`) mais rien à l'écran** → `sent` ne confirme que l'acceptation par le
  service push. Vérifier les permissions de notification du navigateur et du système, le mode Ne pas
  déranger / économie de batterie, et que l'appareil est bien abonné (compteur d'appareils dans le
  panneau et dans **Gestion des utilisateurs**). Consulter l'erreur ou le statut dans les détails de
  l'alerte ou le journal d'audit.
- **Sirène silencieuse** → le navigateur exige souvent une interaction avant de jouer l'audio :
  cliquer une fois sur la page ; vérifier aussi le volume et l'onglet actif. L'acquittement local ne
  change pas l'état de l'alerte sur le serveur.
