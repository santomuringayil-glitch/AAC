/*
 * ESP32 Smart Home & LDR Low-Light Sensor Node
 * AAC System Firmware
 * 
 * Hardware Connections:
 * - Relay 1 (Light): GPIO 26
 * - Relay 2 (Fan):   GPIO 27
 * - Relay 3 (Buzzer): GPIO 14
 * - LDR Sensor:      GPIO 34 (Analog A0)
 * - LED Illuminator: GPIO 12
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

const char* ssid = "YOUR_WIFI_SSID";
const char* password = "YOUR_WIFI_PASSWORD";
const char* serverUrl = "http://192.168.1.100:5000/api/esp32/status"; // Change to Flask Server IP

#define PIN_RELAY_LIGHT 26
#define PIN_RELAY_FAN   27
#define PIN_RELAY_BUZZER 14
#define PIN_LDR         34
#define PIN_LED         12

void setup() {
  Serial.begin(115200);

  pinMode(PIN_RELAY_LIGHT, OUTPUT);
  pinMode(PIN_RELAY_FAN, OUTPUT);
  pinMode(PIN_RELAY_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);

  digitalWrite(PIN_RELAY_LIGHT, LOW);
  digitalWrite(PIN_RELAY_FAN, LOW);
  digitalWrite(PIN_RELAY_BUZZER, LOW);
  digitalWrite(PIN_LED, LOW);

  WiFi.begin(ssid, password);
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nConnected to Wi-Fi!");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    int ldrValue = analogRead(PIN_LDR);
    
    HTTPClient http;
    http.begin(serverUrl);
    http.addHeader("Content-Type", "application/json");

    StaticJsonDocument<128> doc;
    doc["ldr_value"] = ldrValue;
    String requestBody;
    serializeJson(doc, requestBody);

    int httpResponseCode = http.POST(requestBody);
    if (httpResponseCode > 0) {
      String response = http.getString();
      StaticJsonDocument<256> respDoc;
      deserializeJson(respDoc, response);

      bool lightState = respDoc["devices"]["light"];
      bool fanState = respDoc["devices"]["fan"];
      bool buzzerState = respDoc["devices"]["buzzer"];
      bool ledState = respDoc["devices"]["led"];

      digitalWrite(PIN_RELAY_LIGHT, lightState ? HIGH : LOW);
      digitalWrite(PIN_RELAY_FAN, fanState ? HIGH : LOW);
      digitalWrite(PIN_RELAY_BUZZER, buzzerState ? HIGH : LOW);
      digitalWrite(PIN_LED, ledState ? HIGH : LOW);
    }
    http.end();
  }

  delay(1000); // Poll server every 1 second
}
