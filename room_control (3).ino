// room_control.ino  -  ESP32 DevKit: 3 LEDs, 2 fans (relays), LDR module, BLE + terminal test
//
// Pins (the names printed on the board):
//   D18 = night-light LED (turned on by the LDR automatically)
//   D19 = LED 1
//   D21 = LED 2
//   D26 = Relay 1 (Fan 1)
//   D27 = Relay 2 (Fan 2)
//   D34 = LDR module D0
//
// Keys (type in the terminal + Enter, or send the same text over BLE):
//   1 = LED 1 on/off (D19)      2 = LED 2 on/off (D21)
//   3 = Fan 1 on/off            4 = Fan 2 on/off
//   5 = night-light LED (D18) on/off by hand (this pauses the LDR automatic mode)
//   a = LDR automatic mode on/off (D18 follows the LDR)
//   l = print the raw LDR reading      s = print the status      0 = everything off
//   t = quick LDR test mode (short delays)
//   p = flip the relay polarity (use it if the fans run when they should be off, see below)
//   Type ONE key, then Enter (typing words like "LDR auto" is read as separate keys).

#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>

// ---------------------------------------------------------------- settings
const int PIN_NIGHT = 18;  // D18 (the LDR night-light LED)
const int PIN_LED1  = 19;  // D19
const int PIN_LED2  = 21;  // D21
const int PIN_FAN1 = 26;   // D26 -> relay 1 IN
const int PIN_FAN2 = 27;   // D27 -> relay 2 IN
const int PIN_LDR  = 34;   // D34 <- LDR module D0

// Most relay modules switch ON when the signal is LOW ("active LOW"). Others switch ON when it is HIGH.
// Many 5 V relay boards CANNOT be switched OFF by the 3.3 V of an ESP32 pin (the fan then runs all the time).
// So for an active-LOW board the pin is used as "open drain": LOW pulls the relay input to ground (relay ON), and
// "HIGH" lets the pin go (the board's own pull-up to 5 V switches the relay OFF).
// If the fans still behave the wrong way round, press p in the terminal to switch to active-HIGH, then set it here.
bool relayActiveLow = true;
inline int relayLevel(bool on) { return (on == relayActiveLow) ? LOW : HIGH; }

void configRelayPins() {
  uint8_t mode = relayActiveLow ? OUTPUT_OPEN_DRAIN : OUTPUT;
  pinMode(PIN_FAN1, mode);
  pinMode(PIN_FAN2, mode);
}

// Level that D0 gives in the DARK. If the LED comes on in the light, change HIGH to LOW.
#define LDR_DARK_LEVEL HIGH
const unsigned long LDR_DARK_HOLD_MS   = 5000;    // it must stay dark this long before the LED turns on
const unsigned long LDR_BRIGHT_HOLD_MS = 10000;   // it must stay bright this long before the LED turns off
const unsigned long LDR_MIN_ON_MS      = 30000;   // once on, the automatic LED stays on at least this long

#define SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"   // Nordic UART service (works with nRF Connect etc.)
#define RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"   // the app writes the keys here
const char *BLE_NAME = "AAC-Room";

// ---------------------------------------------------------------- state
bool led1 = false, led2 = false, night = false, fan1 = false, fan2 = false;
bool autoMode = true;
bool quickTest = false;   // t = short LDR delays (1 s dark / 2 s bright, no minimum on-time) for testing

void applyOutputs() {
  digitalWrite(PIN_LED1, led1 ? HIGH : LOW);
  digitalWrite(PIN_LED2, led2 ? HIGH : LOW);
  digitalWrite(PIN_NIGHT, night ? HIGH : LOW);
  digitalWrite(PIN_FAN1, relayLevel(fan1));
  digitalWrite(PIN_FAN2, relayLevel(fan2));
}

void printStatus() {
  Serial.printf("relay pins read back: D26=%d D27=%d (%s trigger)\n", digitalRead(PIN_FAN1), digitalRead(PIN_FAN2),
                relayActiveLow ? "active-LOW" : "active-HIGH");
  Serial.printf("LED1(D19)=%s  LED2(D21)=%s  NIGHT(D18)=%s  FAN1=%s  FAN2=%s  | LDR auto=%s  LDR D0=%d (%s)\n",
                led1 ? "ON" : "off", led2 ? "ON" : "off", night ? "ON" : "off",
                fan1 ? "ON" : "off", fan2 ? "ON" : "off", autoMode ? "ON" : "off",
                digitalRead(PIN_LDR), digitalRead(PIN_LDR) == LDR_DARK_LEVEL ? "dark" : "bright");
}

// One key = one command (used by the terminal and by BLE)
void handleCommand(char c) {
  switch (c) {
    case '1': led1 = !led1; Serial.printf("LED 1 (D19) %s\n", led1 ? "ON" : "OFF"); break;
    case '2': led2 = !led2; Serial.printf("LED 2 (D21) %s\n", led2 ? "ON" : "OFF"); break;
    case '3': fan1 = !fan1; Serial.printf("FAN 1 %s\n", fan1 ? "ON" : "OFF"); break;
    case '4': fan2 = !fan2; Serial.printf("FAN 2 %s\n", fan2 ? "ON" : "OFF"); break;
    case '5': night = !night; autoMode = false; Serial.printf("Night LED (D18) %s (LDR auto paused - press a to resume)\n", night ? "ON" : "OFF"); break;
    case 'a': case 'A': autoMode = !autoMode; Serial.printf("LDR automatic mode %s\n", autoMode ? "ON" : "OFF"); break;
    case 'l': case 'L': Serial.printf("LDR D0 = %d (%s)\n", digitalRead(PIN_LDR), digitalRead(PIN_LDR) == LDR_DARK_LEVEL ? "dark" : "bright"); return;
    case 's': case 'S': printStatus(); return;
    case 't': case 'T': quickTest = !quickTest; Serial.printf("LDR quick test mode %s\n", quickTest ? "ON (1 s dark / 2 s bright)" : "OFF (5 s dark / 10 s bright)"); return;
    case 'p': case 'P':
      relayActiveLow = !relayActiveLow;
      configRelayPins();
      Serial.printf("Relay polarity: %s (a fan that is OFF now gets %s on its relay pin)\n",
                    relayActiveLow ? "ON = LOW (active LOW)" : "ON = HIGH (active HIGH)", relayActiveLow ? "HIGH" : "LOW");
      break;
    case '0': led1 = led2 = night = fan1 = fan2 = false; Serial.println("Everything OFF"); break;
    case '\r': case '\n': case ' ': return;
    default: Serial.printf("Unknown key '%c' (use 1-5, a, l, s, p, t, 0)\n", c); return;
  }
  applyOutputs();
}

// ---------------------------------------------------------------- LDR: night light on D18
// Reads D0 five times; a clear majority decides, anything unclear keeps the last answer (ignores short glitches)
bool readDark(bool last) {
  int dark = 0;
  for (int i = 0; i < 5; i++) { if (digitalRead(PIN_LDR) == LDR_DARK_LEVEL) dark++; delayMicroseconds(300); }
  if (dark >= 4) return true;
  if (dark <= 1) return false;
  return last;
}

void ldrTask() {
  static bool started = false, lastDark = false;
  static unsigned long since = 0, onSince = 0;
  unsigned long now = millis();
  bool dark = readDark(lastDark);
  if (!started || dark != lastDark) {                   // the light changed: start the timer again
    if (started) Serial.printf("LDR: sensor says %s\n", dark ? "DARK" : "BRIGHT");
    started = true; lastDark = dark; since = now;
  }
  if (!autoMode) return;
  unsigned long darkHold   = quickTest ? 1000 : LDR_DARK_HOLD_MS;
  unsigned long brightHold = quickTest ? 2000 : LDR_BRIGHT_HOLD_MS;
  unsigned long minOn      = quickTest ? 0    : LDR_MIN_ON_MS;
  if (dark && !night && now - since >= darkHold) {
    night = true; onSince = now; applyOutputs();
    Serial.println("LDR: it stayed dark -> night LED (D18) ON");
  } else if (!dark && night && now - since >= brightHold && now - onSince >= minOn) {
    night = false; applyOutputs();
    Serial.println("LDR: it stayed bright -> night LED (D18) OFF");
  }
}

// ---------------------------------------------------------------- BLE
class RxCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic *c) {
    String v = c->getValue().c_str();
    for (size_t i = 0; i < v.length(); i++) handleCommand(v[i]);
  }
};

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) { Serial.println("BLE: connected"); }
  void onDisconnect(BLEServer *) { Serial.println("BLE: disconnected"); BLEDevice::startAdvertising(); }
};

void setupBle() {
  BLEDevice::init(BLE_NAME);
  BLEServer *server = BLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());
  BLEService *service = server->createService(SERVICE_UUID);
  BLECharacteristic *rx = service->createCharacteristic(RX_UUID, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  rx->setCallbacks(new RxCallbacks());
  service->start();
  BLEAdvertising *adv = BLEDevice::getAdvertising();
  adv->addServiceUUID(SERVICE_UUID);
  adv->setScanResponse(true);
  BLEDevice::startAdvertising();
  Serial.printf("BLE ready: device name \"%s\"\n", BLE_NAME);
}

// ---------------------------------------------------------------- main
void setup() {
  Serial.begin(115200);
  // set the relay pins to OFF before they become outputs, so the fans do not twitch at power-up
  configRelayPins();
  digitalWrite(PIN_FAN1, relayLevel(false));
  digitalWrite(PIN_FAN2, relayLevel(false));
  pinMode(PIN_NIGHT, OUTPUT); pinMode(PIN_LED1, OUTPUT); pinMode(PIN_LED2, OUTPUT);
  pinMode(PIN_LDR, INPUT);
  applyOutputs();
  setupBle();
  Serial.println("Ready. Keys: 1/2 = LED 1/2, 3/4 = Fan 1/2, 5 = night LED, a = LDR auto, l = LDR reading, s = status, p = relay polarity, 0 = all off");
  printStatus();
}

void loop() {
  while (Serial.available()) handleCommand((char)Serial.read());
  ldrTask();
  delay(20);
}
