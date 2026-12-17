# Cold Chain

A single-refrigerator laboratory monitoring application built with Django, Django REST Framework, SQLite, and server-rendered HTML/CSS/JavaScript. It preserves the original `Dht11` measurement model and the `/list/` and `/post/` routes while adding authentication, technician escalation, exposure tracking, reporting, and audit history.

## Web application features

- Username **or email** login, secure POST logout, and role-based backend permissions.
- Live dashboard with real latest measurements, status, anomaly counter T, alert level, exposure duration, stale-data warning, and persistent product-discard events.
- Administrator configuration for temperature/humidity ranges and measurement interval.
- Alert cycles at **T=4 (Level 3)**, **T=7 (Level 2)**, and **T=10 (Level 1)**; ignored Level 1 alerts repeat every three abnormal measurements.
- Authorized alert stopping with user, timestamp, previous level, reason, and audit event. Stopping does not stop measurements or exposure tracking.
- Backend-timestamped temperature exposure tracking. **More than 10 hours** creates one `PRODUCT MUST BE DISCARDED` event; exactly 10 hours does not.
- Measurement gaps are flagged and are never treated as proof of safe conditions.
- Filterable history, native temperature/humidity charts, pagination, and authenticated UTF-8-BOM CSV exports for 1, 3, 6, or 12 calendar months.
- Administrator account/role/telephone management and persistent audit log.
- Device API key authentication and optional `reading_id` idempotency for safe retries.

> The 10-hour rule uses refrigerator **air temperature**, not direct product core temperature. A persistent critical event is intentionally not hidden after the air temperature recovers.

## Prerequisites

- Python 3.12 (the version used by the included virtual environment)
- pip
- No Node.js or frontend build step is required

## Install and run (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Open <http://127.0.0.1:8000/login/>. A superuser automatically receives the application administrator role. Other new accounts are read-only until an administrator assigns a role.

### Environment variables

The application reads process environment variables; `.env.example` documents them but is **not auto-loaded**. For a local PowerShell session:

```powershell
$env:DJANGO_SECRET_KEY = "use-a-long-random-local-secret"
$env:DEVICE_API_KEY = "use-a-different-long-random-device-key"
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,192.168.1.20"  # replace with the server LAN IP
```

For production, set `DJANGO_DEBUG=False`, a strong `DJANGO_SECRET_KEY`, explicit allowed hosts, HTTPS settings, and persistent database storage. Never commit real credentials.

## Run tests

```powershell
.\.venv\Scripts\python.exe manage.py test DHT --verbosity 2
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

The suite uses an isolated test database. Device requests are simulated HTTP API requests; they do not prove that a physical ESP8266 or DHT11 works.

## Main routes

| Route | Purpose |
|---|---|
| `/login/` | Authentication |
| `/` | Live dashboard |
| `/alerts/` | Alert cycles, escalation history, call attempts, stop action |
| `/history/` | Filters, charts, table, CSV controls |
| `/configuration/` | Administrator refrigerator settings |
| `/users/` | Administrator account management |
| `/audit/` | Administrator audit trail |
| `/list/` | Original authenticated history API (`{"data": [...]}`) |
| `/post/` | Original measurement ingestion route; requires `X-Device-Key` |
| `/device/config/` | Authenticated device configuration |
| `/export/csv/?period=1` | CSV export; periods: 1, 3, 6, 12 |

Example simulated ingestion (not a physical hardware test):

```powershell
$headers = @{ "X-Device-Key" = $env:DEVICE_API_KEY; "Content-Type" = "application/json" }
$body = @{ temperature = 9.5; humidity = 55; reading_id = "demo-0001" } | ConvertTo-Json
Invoke-RestMethod -Uri "http://127.0.0.1:8000/post/" -Method Post -Headers $headers -Body $body
```

Use a unique `reading_id` for every real reading. Repeating the same ID returns the existing record without advancing alerts twice.

## Telephone integration

Set `TELEPHONY_PROVIDER` to one of:

- `disabled` (default): records that calls are disabled; no call is placed.
- `simulation`: records **SIMULATED — no real call**; useful only for development.
- `twilio`: submits a real call request using `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_FROM_NUMBER`. `initiated` means the provider accepted the request, **not** that a technician answered. Provider errors are recorded. Credentials and provider availability must be supplied by the project owner.

Technician numbers must use E.164 format, for example `+212612345678`. The current web implementation and provider error handling can be tested without placing real calls. Real Moroccan destination delivery and charges require a funded/configured provider account and have not been physically verified.

## Hardware status

Hardware is not part of the current verification pass. No Arduino `.ino` file was present in the repository during the audit. The backend accepts the original JSON (`temperature`, `humidity`) plus an optional `reading_id`, and exposes interval configuration, but physical compilation, upload, Wi-Fi, sensor readings, and dynamic interval behavior remain unverified.

## Project structure

- `DHT/models.py`: measurements, profiles, configuration, alert cycles, exposures, audit events, call attempts.
- `DHT/services.py`: transactional anomaly, counter, escalation, stop, and exposure business logic.
- `DHT/api.py`: legacy and web/device APIs plus CSV export.
- `DHT/telephony.py`: disabled/simulation/Twilio provider handling and call evidence.
- `DHT/templates/` and `DHT/static/`: complete dependency-free web frontend.
- `DHT/tests.py`: automated backend, business-rule, permission, API, and page tests.
