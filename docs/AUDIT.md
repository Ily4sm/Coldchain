# Initial project audit

## Existing implementation verified before changes

- Django 6.1.3 / Django REST Framework 3.18.3 project using SQLite.
- One app, `DHT`, and one original model, `Dht11(temperature, humidity, date)`.
- Original `GET /list/` serializer contract and `POST /post/` CreateAPIView existed.
- Initial migration had been applied and the database contained **75 measurements** and no users.
- `manage.py check` passed before modifications.
- The old dashboard fetched `/list/` every 10 seconds and displayed only temperature and humidity.

## Initial gaps

| Feature | Initial classification |
|---|---|
| Original models/routes | Implemented; basic Django check verified |
| Physical ESP8266 communication | Not verifiable; no `.ino` present |
| Dashboard | Partial API mockup, not the required frontend |
| Authentication / roles / account management | Missing |
| Backend configuration / device configuration | Missing |
| Temperature + humidity anomaly recording | Missing |
| Persistent T counter / alert cycles / escalation | Missing |
| Alert stopping / authorization / audit history | Missing |
| Ten-hour exposure tracking / data-gap handling | Missing |
| Telephone integration / call evidence | Missing |
| History filters / charts / CSV periods | Missing |
| Audit page / all other required pages | Missing |
| Dependency manifest / environment documentation | Missing |
| Automated tests | Missing |

## Architectural problems addressed

- Original ingestion was unauthenticated; it now requires a device-specific key.
- Original measurements had no persisted anomaly classification or retry identifier.
- `auto_now_add` made controlled exposure-time testing difficult; the timestamp now defaults to `timezone.now` and can be set by trusted backend test/service code.
- The old frontend sorted and selected data entirely in JavaScript; current status and business state now come from backend APIs.
- The initial SECRET_KEY/DEBUG configuration was static; deployment values now come from environment variables.

## Migration policy

`0001_initial` was preserved. `0002_alert_auditlog_callattempt_monitoringstate_and_more` is additive apart from compatible field/default extensions to `Dht11`. The migration was applied successfully and the database still contained all **75 original measurements** afterward.
