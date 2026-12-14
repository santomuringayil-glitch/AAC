# ET AAC — AI-Powered Eye-Tracking AAC, BLE Smart Home & Caregiver System

An assistive Augmentative and Alternative Communication (AAC) platform built for people with severe motor or speech impairments. Using a standard webcam, the system combines calibrated eye tracking with speech output, Bluetooth Low Energy (BLE) smart-home control via ESP32, multi-channel emergency alerting, and live caregiver monitoring on both web and native Android.

---

## Key Features

### 1. Patient Terminal (`http://127.0.0.1:5000/`)
- **Gaze Tracking Pipeline (`eye_gaze.py`):**
  - MediaPipe `FaceLandmarker` (`face_landmarker.task`) + CLAHE low-light enhancement & iris refinement.
  - Pretrained **MobileOne-S0 ONNX** gaze estimator (`mobileone_s0_gaze.onnx`) combined with quality-weighted roll-aligned iris ratios and head pose (`MODEL_VERSION = 6`).
  - **16-point (`4×4`) calibration (`E`)**, leave-one-dot-out cross-validated Ridge Regression + 2D Gaussian RBF warp, **Check accuracy (`V`)**, and **Re-centre (`Z`)**.
  - Async webcam frame grabber (`AsyncCamera`) + `OneEuro` / `GazeSmoother` filtering.
- **Navigation & Selection Modes:**
  - **Pointer Mode** & **Step Mode (`M`)**.
  - **Blink Select (`0.2 s`)** and optional **Gaze Select (`2.0 s` dwell)**, plus mouse/keyboard fallback.
- **Communication & Actions:**
  - 6 communication categories (*Needs*, *Comfort*, *Room*, *Feelings*, *People*, *Answers*).
  - Dual-path speech output (Windows native **SAPI5 / `pyttsx3`** + browser **Web Speech API**).
  - Always-available **I NEED HELP NOW** emergency SOS button and **Call Caregiver / Family** action.
  - Room appliance toggles (**Light 1**, **Light 2**, **Fan**).

### 2. Caregiver Web Console & Native Android App (`ET_AAC_Caregiver`)
- **Caregiver Web Console:** `http://<LAN-IP>:5000/caregiver`
- **Native Android App (`ET_AAC_Caregiver`):** Built with Kotlin and Jetpack Compose across five tabs:
  - **Alerts:** Live webcam feed (`/video_feed`), SOS/medication alarm control (**STOP ALARM**), spoken/text replies to the patient screen, live call handling, background `AlertMonitorService`, and mobile push testing.
  - **Ops:** Real-time Firebase Firestore patient operations log.
  - **Family:** Manage primary caregiver contact, add/edit/pause/remove family contacts visible on the patient UI, and configure call gateway settings.
  - **Smart Home:** Control Light 1, Light 2, and Fan (via server BLE or phone BLE `SmartHomeBleManager`), adjust eye-tracking settings remotely (Pointer/Step mode, Blink/Gaze select, smoothing, CLAHE, remote calibration, TTS/siren tests, remote lock/unlock patient dashboard), and manage **AM/PM Medication Reminders**.
  - **Profile:** 1:1 Caregiver–Patient Firebase login/registration, server URL setup, notification channels, and live diagnostics.

### 3. Multi-Channel Notifications & Calling
- **Firebase Firestore (`firebase_sync.py`):** Syncs profiles, messages, SOS logs, operations, appliances, and medication schedules.
- **Gmail SMTP:** Email alerts and password reset codes (`smtp_email` + Gmail App Password).
- **ntfy.sh Push (`MobilePush(ntfy)`):** Instant mobile push notifications.
- **Twilio Voice & SMS:** Automated voice calls (with duplicate-call guard) and SMS alerts.
- **Optional Channels:** Webhook `POST`, Telegram Bot API, and CallMeBot WhatsApp.

### 4. ESP32 BLE Smart-Home Controller (`room_control.ino` / `room_control (7).ino`)
Communicates with the host over **BLE Nordic UART Service** (`AAC-Room`, UUID `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`):

| ESP32 Pin | Device | Function |
| :--- | :--- | :--- |
| `D18` | Night-light LED | Automatic ambient-dark LED controlled by LDR |
| `D19` | Room Light 1 | Digital output toggled via BLE (`'1'`) |
| `D21` | Room Light 2 | Digital output toggled via BLE (`'2'`) |
| `D22` | Fan Relay `IN` | Active-low open-drain relay toggled via BLE (`'3'`) |
| `D34` | LDR Module `D0` | Digital ambient light input |

---

## Project Structure

- `eye_gaze.py` — Main Python backend, Flask server, computer vision / ONNX gaze pipeline, BLE bridge, and alerting engine.
- `firebase_sync.py` — Cloud Firestore synchronization helper.
- `face_landmarker.task` & `mobileone_s0_gaze.onnx` — Pretrained facial landmark and neural gaze models.
- `ET_AAC_Caregiver/` — Native Kotlin / Jetpack Compose Android Caregiver project.
- `Launch_Caregiver_Emulator.bat` — Helper script to launch the Android emulator cleanly.
- `room_control.ino` / `room_control (7).ino` / `esp32.ino` — ESP32 Arduino BLE smart-home firmware.
- `AAC_Eye_Tracking_Current_IEEE.tex` & `AAC_Eye_Tracking_Current_IEEE.zip` — Updated IEEE conference paper source.
- `report/` — Full LaTeX project report and figures.
- `aac_system/` — Modular reference package and algorithm documentation.

---

## Setup & Running

### 1. Python Dependencies
```bash
pip install mediapipe opencv-python numpy pillow pyttsx3 bleak flask onnxruntime firebase-admin
```

### 2. Local Secrets & Config (Ignored by Git)
Place your own local configuration files next to `eye_gaze.py` (never commit real keys):
- `firebase_key.json` — Firebase Admin SDK service account JSON.
- `caregiver.json` — Created automatically on first run; add `smtp_email`, `smtp_password` (Gmail App Password), `ntfy_topic`, `twilio_sid`, `twilio_token`, and `twilio_from` as needed (or configure from the Caregiver UI).

### 3. Start the Server
```bash
# Default camera (index 0)
python eye_gaze.py

# Use external USB webcam (e.g. Rapoo Camera at index 1)
python eye_gaze.py --camera 1
```
Open `http://127.0.0.1:5000/` for the Patient terminal or `http://<your-PC-LAN-IP>:5000/caregiver` for the Caregiver Console.

### 4. Android App (`ET_AAC_Caregiver`)
Open `ET_AAC_Caregiver/` in Android Studio or build with Gradle:
```bash
cd ET_AAC_Caregiver
./gradlew assembleDebug
```
Connect the Android app to `http://10.0.2.2:5000` (on Android Emulator) or `http://<your-PC-LAN-IP>:5000` (on a physical phone on the same Wi-Fi).
