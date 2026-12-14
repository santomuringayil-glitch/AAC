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
//   p = change the relay mode of FAN 1 (cycles through 3 modes)
//   q = change the relay mode of FAN 2 (cycles through 3 modes)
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

// Each relay has its own mode, because different relay boards need different drive:
//   RM_ACTIVE_HIGH    : relay ON when the pin is HIGH, OFF when LOW
//   RM_ACTIVE_LOW_OD  : relay ON when the pin is pulled LOW, OFF when the pin is released (open drain).
//                       Use this when a 5 V board cannot be switched OFF by the 3.3 V pin.
//   RM_ACTIVE_LOW_PP  : relay ON when the pin is LOW, OFF when the pin is driven HIGH (normal push-pull)
// Press p (Fan 1) or q (Fan 2) in the terminal until the fan behaves correctly, then set the default below.
enum RelayMode { RM_ACTIVE_HIGH, RM_ACTIVE_LOW_OD, RM_ACTIVE_LOW_PP };
RelayMode relayMode[2] = { RM_ACTIVE_LOW_OD, RM_ACTIVE_LOW_OD };   // [0] = Fan 1, [1] = Fan 2
const int relayPin[2] = { PIN_FAN1, PIN_FAN2 };

void configRelay(int i) {
  pinMode(relayPin[i], relayMode[i] == RM_ACTIVE_LOW_OD ? OUTPUT_OPEN_DRAIN : OUTPUT);
}

int relayLevel(int i, bool on) {
  bool activeLow = (relayMode[i] != RM_ACTIVE_HIGH);
  return (on == activeLow) ? LOW : HIGH;
}

const char *relayModeName(int i) {
  switch (relayMode[i]) {
    case RM_ACTIVE_HIGH:   return "active-HIGH";
    case RM_ACTIVE_LOW_OD: return "active-LOW open-drain";
    default:               return "active-LOW push-pull";
  }
}

void cycleRelay(int i) {
  relayMode[i] = (RelayMode)((relayMode[i] + 1) % 3);
  configRelay(i);
  Serial.printf("Fan %d relay mode: %s (the fan is now %s)\n", i + 1, relayModeName(i), (i == 0 ? "off" : "off"));
}

// Level that D0 gives in the DARK. If the LED comes on in the light, change HIGH to LOW.
#define LDR_DARK_LEVEL HIGH
// 0 = react at once (the LED follows the sensor the moment it prints DARK / BRIGHT).
// If the LED flickers or hunts (for example because it shines on the sensor), raise these, e.g. 3000 / 6000 / 20000.
const unsigned long LDR_DARK_HOLD_MS   = 0;       // it must stay dark this long (ms) before the LED turns on
const unsigned long LDR_BRIGHT_HOLD_MS = 0;       // it must stay bright this long (ms) before the LED turns off
const unsigned long LDR_MIN_ON_MS      = 0;       // once on, the automatic LED stays on at least this long (ms)

#define SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"   // Nordic UART service (works with nRF Connect etc.)
#define RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"   // the app writes the keys here
const char *BLE_NAME = "AAC-Room";

// ---------------------------------------------------------------- state
bool led1 = false, led2 = false, night = false, fan1 = false, fan2 = false;
bool autoMode = true;

void applyOutputs() {
  digitalWrite(PIN_LED1, led1 ? HIGH : LOW);
  digitalWrite(PIN_LED2, led2 ? HIGH : LOW);
  digitalWrite(PIN_NIGHT, night ? HIGH : LOW);
  digitalWrite(PIN_FAN1, relayLevel(0, fan1));
  digitalWrite(PIN_FAN2, relayLevel(1, fan2));
}

void printStatus() {
  Serial.printf("relay pins: D26=%d (%s)  D27=%d (%s)\n",
                digitalRead(PIN_FAN1), relayModeName(0), digitalRead(PIN_FAN2), relayModeName(1));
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
    case 'p': case 'P': fan1 = false; cycleRelay(0); break;   // Fan 1 relay mode
    case 'q': case 'Q': fan2 = false; cycleRelay(1); break;   // Fan 2 relay mode
    case '0': led1 = led2 = night = fan1 = fan2 = false; Serial.println("Everything OFF"); break;
    case '\r': case '\n': case ' ': return;
    default: Serial.printf("Unknown key '%c' (use 1-5, a, l, s, p, q, 0)\n", c); return;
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
    if (started) Serial.printf("LDR: sensor says %s (automatic mode %s)\n", dark ? "DARK" : "BRIGHT", autoMode ? "ON" : "OFF - press a");
    started = true; lastDark = dark; since = now;
  }
  if (!autoMode) return;
  if (dark && !night && now - since >= LDR_DARK_HOLD_MS) {
    night = true; onSince = now; applyOutputs();
    Serial.println("LDR: dark -> night LED (D18) ON");
  } else if (!dark && night && now - since >= LDR_BRIGHT_HOLD_MS && now - onSince >= LDR_MIN_ON_MS) {
    night = false; applyOutputs();
    Serial.println("LDR: bright -> night LED (D18) OFF");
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
  configRelay(0);
  configRelay(1);
  digitalWrite(PIN_FAN1, relayLevel(0, false));
  digitalWrite(PIN_FAN2, relayLevel(1, false));
  pinMode(PIN_NIGHT, OUTPUT); pinMode(PIN_LED1, OUTPUT); pinMode(PIN_LED2, OUTPUT);
  pinMode(PIN_LDR, INPUT);
  applyOutputs();
  setupBle();
  Serial.println("Ready. Keys: 1/2 = LED 1/2, 3/4 = Fan 1/2, 5 = night LED, a = LDR auto, l = LDR reading, s = status, p = Fan 1 relay mode, q = Fan 2 relay mode, 0 = all off");
  printStatus();
}

void loop() {
  while (Serial.available()) handleCommand((char)Serial.read());
  ldrTask();
  delay(20);
}
