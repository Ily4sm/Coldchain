# ESP8266 + DHT11 firmware

## Wiring and board

- DHT11 data: **D2** (unchanged from the original project)
- ESP8266EX programmed through the CP210x USB/UART bridge
- Detected local port: **COM6**
- Arduino core used for compilation: `esp8266:esp8266` 3.1.2
- DHT sensor library by Adafruit (and Adafruit Unified Sensor dependency)

## Local secrets

`secrets.h` contains the Wi-Fi credentials and Django device key. It is ignored by Git and must never be committed. `secrets.h.example` documents the required variables. The server must run with the same `DEVICE_API_KEY` value.

`SERVER_BASE_URL` in the `.ino` points to the deployed PythonAnywhere HTTPS URL
(`https://ily4s.pythonanywhere.com`). The ESP8266 must be connected to a Wi-Fi network
with outbound Internet access; for a real deployment, load the server certificate in
`WiFiClientSecure` instead of using `setInsecure()`.

## Behavior

- Preserves the original DHT11 temperature/humidity reads on D2.
- Sends the original `temperature` and `humidity` JSON fields plus a unique `reading_id` and `X-Device-Key` header.
- A failed POST retains the exact payload and ID for retry, preventing duplicate server-side alert advancement.
- Starts with the original 10-second schedule until Django supplies a valid interval.
- Applies `measurement_interval_seconds` from every successful POST response and polls `/device/config/` every five minutes.
- Retains the last valid interval in memory during temporary Wi-Fi outages and retries connectivity without an endless blocking loop.
- Does not print Wi-Fi credentials or the device key to serial.

## Compile and upload with Arduino CLI

The local Arduino IDE includes Arduino CLI at:

```text
%LOCALAPPDATA%\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe
```

From the repository root:

```powershell
$cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
& $cli compile --fqbn esp8266:esp8266:nodemcuv2 coldchain_ino_20261217201555
& $cli upload -p COM6 --fqbn esp8266:esp8266:nodemcuv2 coldchain_ino_20261217201555
```

Alternatively, open the `.ino` in Arduino IDE, select the ESP8266 board previously used successfully, and upload to COM6.

## Physical verification checklist

1. Start Django on the LAN with the matching device key.
2. Compile and upload the sketch.
3. Open Serial Monitor at **115200 baud**.
4. Confirm Wi-Fi connection and HTTP 201 for a new measurement (or HTTP 200 for a confirmed duplicate).
5. Confirm the new timestamp and values appear on the dashboard and in `/list/`.
6. Change the interval in the web configuration and confirm the serial line `Measurement interval updated` and the changed POST cadence.
7. Temporarily stop Django or Wi-Fi, confirm retries, restore communication, and confirm the same `reading_id` does not create duplicates.

Physical results are recorded separately in the project verification report; source files alone do not prove hardware operation.
