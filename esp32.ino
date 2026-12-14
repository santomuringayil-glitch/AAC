// room_control.ino  -  ESP32 DevKit: 3 LEDs, 1 fan (1-channel relay), LDR module, BLE + terminal test
// Replies are sent to BOTH the Serial Monitor and the BLE client (PC terminal / nRF Connect).
//
// Pins (the names printed on the board):
//   D18 = night-light LED (turned on by the LDR automatically)
//   D19 = LED 1
//   D21 = LED 2
//   D22 = Relay IN (Fan)
//   D34 = LDR module D0
//
// Keys (type in the terminal + Enter, or send the same text over BLE):
//   1 = LED 1 on/off (D19)      2 = LED 2 on/off (D21)
//   3 = Fan on/off
//   5 = night-light LED (D18) on/off by hand (this pauses the LDR automatic mode)
//   a = LDR automatic mode on/off (D18 follows the LDR)
//   l = print the raw LDR reading      s = print the status      0 = everything off
//   p = change the relay mode (cycles through 3 modes; use it if the fan runs when it should be off)

#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include <stdarg.h>

// ---------------------------------------------------------------- settings
const int PIN_NIGHT = 18;  // D18 (the LDR night-light LED)
const int PIN_LED1  = 19;  // D19
const int PIN_LED2  = 21;  // D21
const int PIN_FAN   = 22;  // D22 -> relay IN
const int PIN_LDR   = 34;  // D34 <- LDR module D0

enum RelayMode { RM_ACTIVE_HIGH, RM_ACTIVE_LOW_OD, RM_ACTIVE_LOW_PP };
RelayMode relayMode = RM_ACTIVE_LOW_OD;

void configRelay() {
  pinMode(PIN_FAN, relayMode == RM_ACTIVE_LOW_OD ? OUTPUT_OPEN_DRAIN : OUTPUT);
}

int relayLevel(bool on) {
  bool activeLow = (relayMode != RM_ACTIVE_HIGH);
  return (on == activeLow) ? LOW : HIGH;
}

const char *relayModeName() {
  switch (relayMode) {
    case RM_ACTIVE_HIGH:   return "active-HIGH";
    case RM_ACTIVE_LOW_OD: return "active-LOW open-drain";
    default:               return "active-LOW push-pull";
  }
}

// Level that D0 gives in the DARK. If the LED comes on in the light, change HIGH to LOW.
#define LDR_DARK_LEVEL HIGH
const unsigned long LDR_DARK_HOLD_MS   = 0;
const unsigned long LDR_BRIGHT_HOLD_MS = 0;
const unsigned long LDR_MIN_ON_MS      = 0;

#define SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"   // Nordic UART service
#define RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"   // PC -> ESP32 (keys)
#define TX_UUID      "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"   // ESP32 -> PC (replies, notify)
const char *BLE_NAME = "AAC-Room";

BLECharacteristic *txChar = nullptr;
bool bleConnected = false;

// ---------------------------------------------------------------- output to Serial + BLE
// Works like printf. Put "\n" yourself at the end of each line.
void say(const char *fmt, ...) {
  char buf[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
  if (bleConnected && txChar) {
    size_t len = strlen(buf);
    for (size_t i = 0; i < len; i += 20) {          // 20 bytes = safe size for default BLE MTU
      size_t n = (len - i < 20) ? (len - i) : 20;
      txChar->setValue((uint8_t *)(buf + i), n);
      txChar->notify();
      delay(8);
    }
  }
}

// ---------------------------------------------------------------- state
bool led1 = false, led2 = false, night = false, fan = false;
bool autoMode = true;

void applyOutputs() {
  digitalWrite(PIN_LED1, led1 ? HIGH : LOW);
  digitalWrite(PIN_LED2, led2 ? HIGH : LOW);
  digitalWrite(PIN_NIGHT, night ? HIGH : LOW);
  digitalWrite(PIN_FAN, relayLevel(fan));
}

void printStatus() {
  say("relay pin: D%d=%d (%s)\n", PIN_FAN, digitalRead(PIN_FAN), relayModeName());
  say("LED1(D19)=%s  LED2(D21)=%s  NIGHT(D18)=%s  FAN=%s  | LDR auto=%s  LDR D0=%d (%s)\n",
      led1 ? "ON" : "off", led2 ? "ON" : "off", night ? "ON" : "off",
      fan ? "ON" : "off", autoMode ? "ON" : "off",
      digitalRead(PIN_LDR), digitalRead(PIN_LDR) == LDR_DARK_LEVEL ? "dark" : "bright");
}

// One key = one command (used by the terminal and by BLE)
void handleCommand(char c) {
  switch (c) {
    case '1': led1 = !led1; say("LED 1 (D19) %s\n", led1 ? "ON" : "OFF"); break;
    case '2': led2 = !led2; say("LED 2 (D21) %s\n", led2 ? "ON" : "OFF"); break;
    case '3': fan = !fan; say("FAN %s\n", fan ? "ON" : "OFF"); break;
    case '5': night = !night; autoMode = false; say("Night LED (D18) %s (LDR auto paused - press a)\n", night ? "ON" : "OFF"); break;
    case 'a': case 'A': autoMode = !autoMode; say("LDR automatic mode %s\n", autoMode ? "ON" : "OFF"); break;
    case 'l': case 'L': say("LDR D0 = %d (%s)\n", digitalRead(PIN_LDR), digitalRead(PIN_LDR) == LDR_DARK_LEVEL ? "dark" : "bright"); return;
    case 's': case 'S': printStatus(); return;
    case 'p': case 'P':
      fan = false;
      relayMode = (RelayMode)((relayMode + 1) % 3);
      configRelay();
      say("Relay mode: %s (fan OFF - press 3 to test)\n", relayModeName());
      break;
    case '0': led1 = led2 = night = fan = false; say("Everything OFF\n"); break;
    case '\r': case '\n': case ' ': return;
    default: say("Unknown key '%c' (use 1, 2, 3, 5, a, l, s, p, 0)\n", c); return;
  }
  applyOutputs();
}

// ---------------------------------------------------------------- LDR: night light on D18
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
  if (!started || dark != lastDark) {
    if (started) say("LDR: sensor says %s (automatic mode %s)\n", dark ? "DARK" : "BRIGHT", autoMode ? "ON" : "OFF - press a");
    started = true; lastDark = dark; since = now;
  }
  if (!autoMode) return;
  if (dark && !night && now - since >= LDR_DARK_HOLD_MS) {
    night = true; onSince = now; applyOutputs();
    say("LDR: dark -> night LED (D18) ON\n");
  } else if (!dark && night && now - since >= LDR_BRIGHT_HOLD_MS && now - onSince >= LDR_MIN_ON_MS) {
    night = false; applyOutputs();
    say("LDR: bright -> night LED (D18) OFF\n");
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
  void onConnect(BLEServer *) { bleConnected = true; Serial.println("BLE: connected"); }
  void onDisconnect(BLEServer *) {
    bleConnected = false;
    Serial.println("BLE: disconnected");
    BLEDevice::startAdvertising();
  }
};

void setupBle() {
  BLEDevice::init(BLE_NAME);
  BLEServer *server = BLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());
  BLEService *service = server->createService(SERVICE_UUID);

  // PC -> ESP32
  BLECharacteristic *rx = service->createCharacteristic(
      RX_UUID, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  rx->setCallbacks(new RxCallbacks());

  // ESP32 -> PC (notify)
  txChar = service->createCharacteristic(TX_UUID, BLECharacteristic::PROPERTY_NOTIFY);
  txChar->addDescriptor(new BLE2902());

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
  configRelay();
  digitalWrite(PIN_FAN, relayLevel(false));
  pinMode(PIN_NIGHT, OUTPUT); pinMode(PIN_LED1, OUTPUT); pinMode(PIN_LED2, OUTPUT);
  pinMode(PIN_LDR, INPUT);
  applyOutputs();
  setupBle();
  Serial.println("Ready. Keys: 1/2 = LED 1/2, 3 = Fan, 5 = night LED, a = LDR auto, l = LDR reading, s = status, p = relay mode, 0 = all off");
  printStatus();
}

void loop() {
  while (Serial.available()) handleCommand((char)Serial.read());
  ldrTask();
  delay(20);
}
