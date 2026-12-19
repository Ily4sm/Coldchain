#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecure.h>
#include <DHT.h>
#include "secrets.h"  // Local only: Wi-Fi credentials and DEVICE_API_KEY.

#define DHTPIN D2
#define DHTTYPE DHT11

DHT dht(DHTPIN, DHTTYPE);

// Public URL of the deployed Django server (PythonAnywhere). The ESP8266 uses HTTPS without certificate verification for this demo.
const char* SERVER_BASE_URL = "https://ily4s.pythonanywhere.com";

const unsigned long DEFAULT_MEASUREMENT_INTERVAL_MS = 10000UL; // Original 10 s until configured.
const unsigned long CONFIG_POLL_INTERVAL_MS = 300000UL;        // 5 minutes.
const unsigned long POST_RETRY_INTERVAL_MS = 10000UL;
const unsigned long WIFI_RETRY_INTERVAL_MS = 15000UL;
const unsigned long SENSOR_RETRY_INTERVAL_MS = 5000UL;

unsigned long measurementIntervalMs = DEFAULT_MEASUREMENT_INTERVAL_MS;
unsigned long nextMeasurementAt = 0;
unsigned long nextConfigFetchAt = 0;
unsigned long nextPostAttemptAt = 0;
unsigned long nextWifiAttemptAt = 0;
unsigned int readingSequence = 0;

String bootId;
String pendingPayload;
bool pendingReading = false;

bool timeReached(unsigned long now, unsigned long target) {
  // Subtraction keeps millis() comparisons safe when the counter wraps.
  return (long)(now - target) >= 0;
}

bool ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) {
    return true;
  }

  unsigned long now = millis();
  if (timeReached(now, nextWifiAttemptAt)) {
    Serial.println("Wi-Fi disconnected; retrying without losing configuration");
    WiFi.disconnect(false);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    nextWifiAttemptAt = now + WIFI_RETRY_INTERVAL_MS;
  }
  return false;
}

bool applyIntervalFromJson(const String& json) {
  int keyPosition = json.indexOf("\"measurement_interval_seconds\"");
  if (keyPosition < 0) {
    return false;
  }
  int colon = json.indexOf(':', keyPosition);
  if (colon < 0) {
    return false;
  }
  int comma = json.indexOf(',', colon + 1);
  int brace = json.indexOf('}', colon + 1);
  int end = brace;
  if (comma >= 0 && (end < 0 || comma < end)) {
    end = comma;
  }
  if (end < 0) {
    return false;
  }

  String value = json.substring(colon + 1, end);
  value.trim();
  long seconds = value.toInt();
  // Django currently offers 1–15 minutes. Wider valid limits allow safe future use.
  if (seconds < 60 || seconds > 86400) {
    Serial.println("Ignored invalid measurement interval from server");
    return false;
  }

  unsigned long newInterval = (unsigned long)seconds * 1000UL;
  if (newInterval != measurementIntervalMs) {
    measurementIntervalMs = newInterval;
    if (!pendingReading) {
      nextMeasurementAt = millis() + measurementIntervalMs;
    }
    Serial.print("Measurement interval updated: ");
    Serial.print(seconds);
    Serial.println(" seconds");
  }
  return true;
}

bool fetchConfiguration() {
  WiFiClientSecure client;
  client.setInsecure();
  HTTPClient http;
  String url = String(SERVER_BASE_URL) + "/device/config/";
  http.setTimeout(8000);
  http.setReuse(false);
  if (!http.begin(client, url)) {
    nextConfigFetchAt = millis() + CONFIG_POLL_INTERVAL_MS;
    return false;
  }
  http.addHeader("X-Device-Key", DEVICE_API_KEY);
  http.addHeader("Accept", "application/json");
  int httpCode = http.GET();
  String response = httpCode > 0 ? http.getString() : "";
  bool success = false;

  if (httpCode == HTTP_CODE_OK) {
    success = applyIntervalFromJson(response);
    if (!success) {
      Serial.println("Configuration response had no valid interval");
    }
  } else {
    Serial.print("Configuration GET failed: ");
    Serial.println(httpCode);
  }
  http.end();
  // Poll every five minutes even on failure; POST responses also carry the interval.
  nextConfigFetchAt = millis() + CONFIG_POLL_INTERVAL_MS;
  return success;
}

bool postPendingReading() {
  WiFiClientSecure client;
  client.setInsecure();
  HTTPClient http;
  String url = String(SERVER_BASE_URL) + "/post/";
  http.setTimeout(10000);
  http.setReuse(false);
  if (!http.begin(client, url)) {
    nextPostAttemptAt = millis() + POST_RETRY_INTERVAL_MS;
    return false;
  }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_API_KEY);

  // Retries use the exact same payload and reading_id for server-side idempotency.
  int httpCode = http.POST(pendingPayload);
  String response = httpCode > 0 ? http.getString() : "";
  bool success = httpCode == HTTP_CODE_OK || httpCode == HTTP_CODE_CREATED;

  Serial.print("Measurement POST HTTP: ");
  Serial.println(httpCode);
  if (success) {
    applyIntervalFromJson(response);
    pendingReading = false;
    pendingPayload = "";
    nextMeasurementAt = millis() + measurementIntervalMs;
    nextConfigFetchAt = millis() + CONFIG_POLL_INTERVAL_MS;
    Serial.println(response.indexOf("\"duplicate\":true") >= 0
                   ? "Server confirmed an already-received reading"
                   : "Measurement recorded by Django");
  } else {
    if (httpCode > 0) {
      Serial.println(response);
    } else {
      Serial.println(http.errorToString(httpCode));
    }
    Serial.println("Keeping the same reading for a safe retry");
    nextPostAttemptAt = millis() + POST_RETRY_INTERVAL_MS;
  }
  http.end();
  return success;
}

void createMeasurement() {
  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();
  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("DHT11 read error; retrying in 5 seconds");
    nextMeasurementAt = millis() + SENSOR_RETRY_INTERVAL_MS;
    return;
  }

  readingSequence++;
  String readingId = bootId + "-" + String(readingSequence);
  pendingPayload = "{\"temperature\":" + String(temperature, 1)
                 + ",\"humidity\":" + String(humidity, 1)
                 + ",\"reading_id\":\"" + readingId + "\"}";
  pendingReading = true;
  nextPostAttemptAt = millis();
  Serial.println("Sensor reading prepared");
}

void setup() {
  Serial.begin(115200);
  delay(100);
  dht.begin();

  // Chip/flash IDs plus boot timing distinguish reading IDs across restarts.
  bootId = String(ESP.getChipId(), HEX) + "-"
         + String(ESP.getFlashChipId(), HEX) + "-"
         + String(micros(), HEX);

  WiFi.mode(WIFI_STA);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("Cold Chain starting; connecting to Wi-Fi");

  nextConfigFetchAt = millis();
  nextMeasurementAt = millis() + 2000;  // DHT11 warm-up.
  nextWifiAttemptAt = millis() + WIFI_RETRY_INTERVAL_MS;
}

void loop() {
  if (!ensureWiFi()) {
    delay(50);
    return;
  }

  unsigned long now = millis();
  if (timeReached(now, nextConfigFetchAt)) {
    fetchConfiguration();
  }

  now = millis();
  if (pendingReading && timeReached(now, nextPostAttemptAt)) {
    postPendingReading();
  } else if (!pendingReading && timeReached(now, nextMeasurementAt)) {
    createMeasurement();
  }
  delay(50);
}
