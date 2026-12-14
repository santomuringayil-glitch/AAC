import os
import json
import time
from datetime import datetime

DB_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'db.json')

DEFAULT_DB = {
    "user_profile": {
        "name": "Alex Smith",
        "age": 42,
        "notes": "Patient with ALS, using eye-gaze AAC system.",
        "dwell_time_ms": 1200
    },
    "caregivers": [
        {
            "id": "cg_1",
            "username": "caregiver",
            "password": "password123",
            "name": "Dr. Sarah Johnson",
            "created_at": "2026-09-09 09:00:00"
        }
    ],
    "calibration": {
        "is_calibrated": False,
        "points": {
            "center": [0.5, 0.5],
            "left": [0.3, 0.5],
            "right": [0.7, 0.5],
            "up": [0.5, 0.3],
            "down": [0.5, 0.7]
        },
        "last_updated": None
    },
    "medications": [
        {
            "id": "med_1",
            "name": "Riluzole",
            "dose": "50mg",
            "time": "09:00",
            "status": "ACKNOWLEDGED",
            "last_ack": "2026-09-09 09:00:00"
        },
        {
            "id": "med_2",
            "name": "Multivitamin",
            "dose": "1 Tablet",
            "time": "14:00",
            "status": "PENDING",
            "last_ack": None
        }
    ],
    "logs": [
        {
            "id": "log_1",
            "timestamp": "2026-09-09 09:00:00",
            "type": "SYSTEM",
            "text": "AAC System Initialized",
            "action": "SYSTEM_START"
        }
    ],
    "emergency": {
        "active": False,
        "last_trigger": None,
        "history": []
    },
    "devices": {
        "light": False,
        "fan": False,
        "buzzer": False,
        "ldr_dark": False,
        "led": False,
        "last_update": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
}

class DatabaseService:
    def __init__(self):
        self.db_path = DB_FILE
        self._ensure_db()

    def _ensure_db(self):
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        if not os.path.exists(self.db_path):
            self._save(DEFAULT_DB)

    def _load(self):
        try:
            with open(self.db_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return DEFAULT_DB

    def _save(self, data):
        with open(self.db_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)

    def get_profile(self):
        return self._load().get("user_profile", DEFAULT_DB["user_profile"])

    def update_profile(self, profile_data):
        db = self._load()
        db["user_profile"].update(profile_data)
        self._save(db)
        self.add_log("PATIENT_PROFILE", f"Updated patient profile: {db['user_profile'].get('name')}", "PROFILE_UPDATE")
        return db["user_profile"]

    def get_caregivers(self):
        return self._load().get("caregivers", [])

    def register_caregiver(self, username, password, name, patient_name="Alex Smith", patient_age=42):
        db = self._load()
        caregivers = db.get("caregivers", [])
        
        # Check existing username
        for cg in caregivers:
            if cg["username"].lower() == username.lower():
                return None, "Username already exists."

        new_cg = {
            "id": f"cg_{int(time.time())}",
            "username": username,
            "password": password,
            "name": name,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        caregivers.append(new_cg)
        db["caregivers"] = caregivers
        
        # Update Patient Name if provided
        if patient_name:
            db["user_profile"]["name"] = patient_name
            db["user_profile"]["age"] = patient_age
            
        self._save(db)
        self.add_log("AUTH", f"New Caregiver Registered: {name} ({username})", "CAREGIVER_REGISTER")
        return new_cg, None

    def authenticate_caregiver(self, username, password):
        db = self._load()
        caregivers = db.get("caregivers", [])
        u_clean = str(username).strip().lower() if username else ""
        p_clean = str(password).strip() if password else ""
        
        for cg in caregivers:
            if cg.get("username", "").strip().lower() == u_clean and cg.get("password", "").strip() == p_clean:
                self.add_log("AUTH", f"Caregiver Logged In: {cg.get('name')} ({username})", "CAREGIVER_LOGIN")
                return cg
        
        # Robust demo fallback
        if (u_clean == "caregiver" or u_clean == "admin") and (p_clean == "password123" or p_clean == "admin"):
            demo_cg = {"id": "cg_demo", "username": "caregiver", "name": "Primary Caregiver"}
            self.add_log("AUTH", "Caregiver Logged In via Demo Account", "CAREGIVER_LOGIN")
            return demo_cg

        return None

    def get_calibration(self):
        return self._load().get("calibration", DEFAULT_DB["calibration"])

    def save_calibration(self, points):
        db = self._load()
        db["calibration"] = {
            "is_calibrated": True,
            "points": points,
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        self._save(db)
        self.add_log("CALIBRATION", "Personalized 5-Point Calibration Saved", "CALIBRATE_SUCCESS")
        return db["calibration"]

    def get_medications(self):
        return self._load().get("medications", [])

    def add_medication(self, name, dose, time_str):
        db = self._load()
        med_id = f"med_{int(time.time())}"
        new_med = {
            "id": med_id,
            "name": name,
            "dose": dose,
            "time": time_str,
            "status": "PENDING",
            "last_ack": None
        }
        db["medications"].append(new_med)
        self._save(db)
        self.add_log("MEDICATION", f"Scheduled medication: {name} ({dose}) at {time_str}", "MED_SCHEDULED")
        return new_med

    def acknowledge_medication(self, med_id):
        db = self._load()
        for med in db["medications"]:
            if med["id"] == med_id:
                med["status"] = "ACKNOWLEDGED"
                med["last_ack"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.add_log("MEDICATION", f"Patient acknowledged medication: {med['name']}", "MED_ACKNOWLEDGED")
                break
        self._save(db)
        return db["medications"]

    def add_log(self, log_type, text, action):
        db = self._load()
        log_entry = {
            "id": f"log_{int(time.time()*1000)}",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "type": log_type,
            "text": text,
            "action": action
        }
        db["logs"].insert(0, log_entry)
        # Keep latest 100 logs
        db["logs"] = db["logs"][:100]
        self._save(db)
        return log_entry

    def get_logs(self, limit=50):
        db = self._load()
        return db.get("logs", [])[:limit]

    def trigger_sos(self):
        db = self._load()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        db["emergency"] = {
            "active": True,
            "last_trigger": now,
            "history": db.get("emergency", {}).get("history", []) + [now]
        }
        db["devices"]["buzzer"] = True
        self._save(db)
        self.add_log("EMERGENCY", "🚨 EMERGENCY SOS TRIGGERED BY PATIENT", "SOS_ALERT")
        return db["emergency"]

    def dismiss_sos(self):
        db = self._load()
        db["emergency"]["active"] = False
        db["devices"]["buzzer"] = False
        self._save(db)
        self.add_log("EMERGENCY", "Emergency SOS dismissed by caregiver", "SOS_DISMISSED")
        return db["emergency"]

    def get_emergency_status(self):
        return self._load().get("emergency", {"active": False, "last_trigger": None})

    def get_devices(self):
        return self._load().get("devices", DEFAULT_DB["devices"])

    def update_device(self, device_name, state):
        db = self._load()
        if device_name in db["devices"]:
            db["devices"][device_name] = bool(state)
            db["devices"]["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save(db)
            self.add_log("SMART_HOME", f"Device {device_name.upper()} toggled to {state}", f"DEVICE_{device_name.upper()}_{state}")
        return db["devices"]

db_service = DatabaseService()
