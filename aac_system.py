#!/usr/bin/env python3
"""
AI-Powered AAC with Eye Tracking and Smart Home Control  --  software side (single file)
=======================================================================================

Run from a terminal:

    pip install flask opencv-python mediapipe pyttsx3 requests
    python aac_system.py                 # real webcam, patient UI at http://127.0.0.1:5000
    python aac_system.py --sim           # no camera: simulate gaze with keyboard (A / S / D)
    python aac_system.py --selftest      # logic tests, no camera / network needed
    python aac_system.py --add-caregiver alice      # create / update a caregiver login
    python aac_system.py --add-user bob --role patient   # create a patient login (desktop app)
    python aac_system.py --host 0.0.0.0  # let caregivers on the LAN reach /caregiver

Pages
    /            patient terminal      (localhost only)
    /caregiver   caregiver dashboard   (login required)

Optional integrations (core AAC works without either -- FR-17)
    ESP32 relays/LDR : export ESP32_URL=http://192.168.1.50
        firmware is expected to answer   GET /light/on|off   GET /fan/on|off   GET /ldr
        (GPIO26 light relay, GPIO27 fan relay, GPIO34 LDR) -> adapt HW_PATHS below if yours differs.
    Firebase RTDB    : export FIREBASE_API_KEY=<web API key>      (or VIMAL_FIREBASE_API_KEY, or put it in .env)
                       export FIREBASE_DB_URL=...                  (default: vimal-aac-system project)
                       export FIREBASE_AUTH=<optional database secret / token>
        Remote commands are only as safe as your deployed database rules. Verify them (PRD P0).

Other settings: ET_PATIENT_ID, ET_PATIENT_NAME, ET_CAMERA (index), ET_PORT.
This is an educational prototype, not a certified medical device.
"""

import argparse
import collections
import getpass
import hashlib
import html
import json
import logging
import os
import queue
import random
import secrets
import statistics
import sys
import threading
import time
from pathlib import Path

try:
    from flask import Flask, Response, abort, jsonify, redirect, request, session
except ImportError:
    sys.exit("Flask is required:  pip install flask")

try:
    import cv2
except ImportError:
    cv2 = None
try:
    import numpy as np
except ImportError:
    np = None
try:
    import mediapipe as mp
except ImportError:
    mp = None
try:
    import pyttsx3
except ImportError:
    pyttsx3 = None
try:
    import requests
except ImportError:
    requests = None
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# --------------------------------------------------------------------------- constants
DATA_DIR = Path("data")
CONFIG_FILE = DATA_DIR / "patient_config.json"
CALIB_FILE = DATA_DIR / "gaze_calibration.json"
SCREEN_CALIB_FILE = DATA_DIR / "screen_calibration.json"
USERS_FILE = DATA_DIR / "users.json"
EVENTS_FILE = DATA_DIR / "events.jsonl"
SECRET_FILE = DATA_DIR / "secret_key"

DWELL_SECONDS = 2.0          # hold CENTER this long to complete one dwell
DWELL_COUNT = 2              # number of consecutive dwells required to select (double-dwell)
NAV_REPEAT_SECONDS = 1.0     # keep looking LEFT/RIGHT -> move again after this
CALIB_PREP_SECONDS = 4.0     # get-ready time before each direction is sampled
CALIB_SAMPLES = 25           # samples per direction
MIN_GAP = 0.025              # minimum separation between direction means
BLINK_EAR = 0.15             # eye openness below this -> treat as blink
SMOOTH_WINDOW = 5
STABLE_FRAMES = 2            # a new direction must repeat this many frames before it is accepted
MIN_EYE_SPAN = 0.08          # outer-corner distance / image width; below this the face is too far away
CLAHE_CLIP = 2.0             # low-light contrast enhancement strength
CLAHE_GRID = (8, 8)
HYSTERESIS = 0.12            # fraction of the zone gap: harder to leave the current LEFT/CENTER/RIGHT zone
MAX_EYE_DISAGREE = 0.30      # left/right eye ratios further apart than this = bad frame, skip it
# Screen-pointer calibration (x, y as a fraction of the choices area): 3 x 3 grid of targets
SCREEN_POINTS = [(x, y) for y in (0.12, 0.5, 0.88) for x in (0.1, 0.5, 0.9)]
SCREEN_PREP_SECONDS = 1.8    # time to move the eyes to each new dot before sampling
SCREEN_SAMPLES = 20          # samples per dot
SCREEN_MAX_RMS = 0.22        # reject a calibration whose fit error is worse than this (fraction of screen)

ALLOWED_COMMANDS = {"calibrate", "cancel_calibration", "reset_calibration", "light_on",
                    "light_off", "fan_on", "fan_off", "speak", "sos_acknowledge", "calibrate_screen"}
HW_PATHS = {"light": "/light/{s}", "fan": "/fan/{s}", "ldr": "/ldr"}

AAC_OPTIONS = [   # 21 choices = the 3 x 7 grid of the patient screen
    {"category": "Basic", "label": "Yes", "speech": "Yes."},
    {"category": "Basic", "label": "No", "speech": "No."},
    {"category": "Basic", "label": "Please", "speech": "Please."},
    {"category": "Basic", "label": "Thank you", "speech": "Thank you."},
    {"category": "Needs", "label": "Water", "speech": "I would like some water."},
    {"category": "Needs", "label": "Food", "speech": "I am hungry."},
    {"category": "Needs", "label": "Toilet", "speech": "I need to use the toilet."},
    {"category": "Needs", "label": "Medicine", "speech": "I need my medicine."},
    {"category": "Needs", "label": "Rest", "speech": "I would like to rest."},
    {"category": "Comfort", "label": "In pain", "speech": "I am in pain. Please help me."},
    {"category": "Comfort", "label": "Too hot", "speech": "I am too hot."},
    {"category": "Comfort", "label": "Too cold", "speech": "I am cold."},
    {"category": "Comfort", "label": "Change position", "speech": "Please help me change position."},
    {"category": "Feelings", "label": "I am okay", "speech": "I am feeling okay."},
    {"category": "Feelings", "label": "I am tired", "speech": "I am tired."},
    {"category": "Feelings", "label": "I am worried", "speech": "I am worried. Please stay with me."},
    {"category": "Room", "label": "Light on / off", "speech": "Please toggle the light.",
     "action": ("light", "toggle")},
    {"category": "Room", "label": "Fan on / off", "speech": "Please toggle the fan.",
     "action": ("fan", "toggle")},
    {"category": "People", "label": "Call family", "speech": "Please call my family."},
    {"category": "People", "label": "Come here", "speech": "Please come here."},
    {"category": "Emergency", "label": "CALL CAREGIVER (SOS)",
     "speech": "I need help now. Please come.", "sos": True},
]

# What the caregiver sees when the patient picks a choice (shown live, no speech needed).
CAREGIVER_MESSAGES = {
    "Yes": "Patient said Yes", "No": "Patient said No", "Please": "Patient said Please",
    "Thank you": "Patient said Thank you",
    "Water": "Patient wants water", "Food": "Patient is hungry and wants food",
    "Toilet": "Patient needs the toilet", "Medicine": "Patient needs their medicine",
    "Rest": "Patient wants to rest",
    "In pain": "Patient is in pain", "Too hot": "Patient is too hot", "Too cold": "Patient is too cold",
    "Change position": "Patient needs help changing position",
    "I am okay": "Patient says they are okay", "I am tired": "Patient is tired",
    "I am worried": "Patient is worried and wants company",
    "Light on / off": "Patient asked to switch the light on/off",
    "Fan on / off": "Patient asked to switch the fan on/off",
    "Call family": "Patient wants to call their family", "Come here": "Patient wants you to come",
    "CALL CAREGIVER (SOS)": "EMERGENCY: patient needs help now",
}
URGENT_LABELS = {"In pain", "Medicine", "Toilet", "Change position", "I am worried", "Come here"}


def caregiver_message(opt):
    return CAREGIVER_MESSAGES.get(opt["label"]) or "Patient chose: %s" % opt["label"]


log = logging.getLogger("aac")


# --------------------------------------------------------------------------- helpers
def ensure_data_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    ensure_data_dir()
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_patient_config():
    """FR-11: patient id from ET_PATIENT_ID or data/patient_config.json."""
    cfg = load_json(CONFIG_FILE, {}) or {}
    pid = os.environ.get("ET_PATIENT_ID") or cfg.get("patient_id")
    if not pid:
        pid = "patient-001"
    name = os.environ.get("ET_PATIENT_NAME") or cfg.get("patient_name") or "Patient"
    cfg = {"patient_id": pid, "patient_name": name, "ownerId": cfg.get("ownerId", "")}
    if not CONFIG_FILE.exists():
        save_json(CONFIG_FILE, cfg)
    # persistent anonymous device identity
    dev = load_json(DATA_DIR / "device_id.json", {}) or {}
    if "device_id" not in dev:
        dev = {"device_id": "dev-" + secrets.token_hex(8)}
        save_json(DATA_DIR / "device_id.json", dev)
    cfg["device_id"] = dev["device_id"]
    return cfg


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return salt, h.hex()


ROLES = ("patient", "caregiver")
_login_failures = collections.defaultdict(list)


def account_role(rec):
    """Old users.json entries have no role: they were caregiver logins."""
    return (rec or {}).get("role", "caregiver")


def role_has_account(role):
    users = load_json(USERS_FILE, {}) or {}
    return any(account_role(r) == role for r in users.values() if isinstance(r, dict))


def create_account(username, password, role, patient_id=None):
    """Returns (ok, message). Passwords are stored salted + PBKDF2-hashed, never in plain text."""
    username = str(username or "").strip()
    if role not in ROLES:
        return False, "Unknown role."
    if not (3 <= len(username) <= 40) or any(c.isspace() for c in username):
        return False, "Username must be 3-40 characters with no spaces."
    if len(password or "") < 8:
        return False, "Password must be at least 8 characters."
    ensure_data_dir()
    users = load_json(USERS_FILE, {}) or {}
    if username in users:
        return False, "That username is already taken."
    salt, h = hash_password(password)
    rec = {"salt": salt, "hash": h, "role": role}
    if role == "caregiver":
        rec["patients"] = [patient_id] if patient_id else []
    users[username] = rec
    save_json(USERS_FILE, users)
    return True, "Account created."


def authenticate(username, password, role=None):
    """Check a login. If role is provided, checks role. If role is None, automatically detects and returns (ok, message, detected_role)."""
    now = time.time()
    role_key = role or "any"
    _login_failures[role_key] = [t for t in _login_failures[role_key] if now - t < 300]
    if len(_login_failures[role_key]) >= 5:
        if role is None:
            return False, "Too many attempts. Wait 5 minutes.", None
        return False, "Too many attempts. Wait 5 minutes."
    rec = (load_json(USERS_FILE, {}) or {}).get(str(username or "").strip())
    if isinstance(rec, dict) and "salt" in rec:
        _, h = hash_password(password or "", rec["salt"])
        if secrets.compare_digest(h, rec["hash"]):
            user_role = account_role(rec)
            if role is not None and user_role != role:
                return False, "This is a %s account." % user_role.title()
            if role is None:
                return True, "", user_role
            return True, ""
    else:
        hash_password(password or "")          # keep timing similar for unknown users
    _login_failures[role_key].append(now)
    if role is None:
        return False, "Invalid username or password.", None
    return False, "Invalid username or password."


# --------------------------------------------------------------------------- calibration
class Calibration:
    """Patient-specific LEFT/CENTER/RIGHT interpretation (FR-04, FR-05)."""

    def __init__(self, patient_id):
        self.patient_id = patient_id
        self.profile = None
        self.load()

    def load(self):
        data = load_json(CALIB_FILE)
        # changing patient resets the profile (FR-05)
        if data and data.get("patient_id") == self.patient_id and data.get("means"):
            self.profile = data
        else:
            self.profile = None

    def set(self, profile):
        self.profile = dict(profile, patient_id=self.patient_id, saved=time.time())
        save_json(CALIB_FILE, self.profile)

    def reset(self):
        self.profile = None
        try:
            CALIB_FILE.unlink()
        except OSError:
            pass

    @property
    def ready(self):
        return self.profile is not None

    def classify(self, value, prev=None):
        """prev = last accepted direction; it adds hysteresis so a value sitting on a boundary
        does not flicker between two zones."""
        if value is None or not self.profile:
            return "NONE"
        if self.profile.get("invert"):      # webcam image is mirrored the other way
            value = 1.0 - value
        m = self.profile["means"]
        t_left = (m["LEFT"] + m["CENTER"]) / 2
        t_right = (m["CENTER"] + m["RIGHT"]) / 2
        h = HYSTERESIS * min(m["CENTER"] - m["LEFT"], m["RIGHT"] - m["CENTER"])
        if prev == "LEFT":
            t_left += h
        elif prev == "CENTER":
            t_left -= h
            t_right += h
        elif prev == "RIGHT":
            t_right -= h
        if value < t_left:
            return "LEFT"
        if value > t_right:
            return "RIGHT"
        return "CENTER"


class Calibrator:
    """LEFT -> CENTER -> RIGHT -> COMPLETE, 25 samples per direction, with validation."""
    SEQ = ["LEFT", "CENTER", "RIGHT"]

    def __init__(self):
        self.reset()

    def reset(self):
        self.state = "IDLE"
        self.samples = {d: [] for d in self.SEQ}
        self.phase_start = 0.0
        self.message = ""
        self.result = None

    @property
    def active(self):
        return self.state in self.SEQ

    def start(self, now):
        self.reset()
        self.state = "LEFT"
        self.phase_start = now
        self.message = "Look LEFT and hold"

    def cancel(self):
        self.reset()
        self.message = "Calibration cancelled"

    def prep_remaining(self, now):
        return max(0.0, CALIB_PREP_SECONDS - (now - self.phase_start)) if self.active else 0.0

    def progress(self):
        if self.state in self.SEQ:
            return len(self.samples[self.state]) / CALIB_SAMPLES
        return 1.0 if self.state == "COMPLETE" else 0.0

    def feed(self, value, now):
        """Returns the profile when calibration completes successfully."""
        if not self.active or value is None:
            return None
        if now - self.phase_start < CALIB_PREP_SECONDS:
            return None
        self.samples[self.state].append(value)
        if len(self.samples[self.state]) < CALIB_SAMPLES:
            return None
        idx = self.SEQ.index(self.state)
        if idx < 2:
            self.state = self.SEQ[idx + 1]
            self.phase_start = now
            self.message = "Look %s and hold" % self.state
            return None
        ok, msg, profile = self.validate(self.samples)
        self.message = msg
        self.state = "COMPLETE" if ok else "FAILED"
        self.result = profile
        return profile if ok else None

    @staticmethod
    def validate(samples):
        raw = {d: statistics.median(samples[d]) for d in samples}
        nums = "L %.3f / C %.3f / R %.3f" % (raw["LEFT"], raw["CENTER"], raw["RIGHT"])
        invert = False
        if raw["LEFT"] > raw["CENTER"] > raw["RIGHT"]:
            # Some webcams already mirror the picture, so the value falls from left to right.
            # Accept it and flip the scale so everything downstream sees LEFT < CENTER < RIGHT.
            invert = True
            samples = {d: [1.0 - x for x in samples[d]] for d in samples}
        means = {d: statistics.median(samples[d]) for d in samples}
        stds = {d: statistics.pstdev(samples[d]) for d in samples}
        if not (means["LEFT"] < means["CENTER"] < means["RIGHT"]):
            return False, "Invalid order (%s). Move your EYES clearly to each side, head still." % nums, None
        gap = min(means["CENTER"] - means["LEFT"], means["RIGHT"] - means["CENTER"])
        if gap < MIN_GAP:
            return False, "Directions too close (%s, gap %.3f, need %.3f) - look further to each side" % (
                nums, gap, MIN_GAP), None
        if max(stds.values()) > gap:
            return False, "Tracking too unstable (%s, jitter %.3f) - better light, hold steady" % (
                nums, max(stds.values())), None
        return True, "Calibration complete", {"means": means, "stds": stds, "samples": CALIB_SAMPLES,
                                              "invert": invert}


# --------------------------------------------------------------------------- screen pointer
def _terms(z):
    hx, vy, yaw, pitch = z
    return [1.0, hx, vy, yaw, pitch, hx * vy, hx * hx, vy * vy]


def fit_screen_model(samples):
    """samples = [((tx, ty), (hx, vy, yaw, pitch)), ...]  ->  (ok, message, model).
    Ridge-regularised quadratic regression from eye + head features to screen position."""
    if np is None:
        return False, "numpy is required for pointer calibration (pip install numpy)", None
    T = np.array([t for t, _ in samples], dtype=float)
    X = np.array([f for _, f in samples], dtype=float)
    keep = np.ones(len(X), dtype=bool)
    medians = []
    for tgt in sorted({tuple(t) for t in T.tolist()}):          # drop outlier frames (glances, blinks)
        idx = np.where((T == tgt).all(axis=1))[0]
        med = np.median(X[idx], axis=0)
        mad = np.maximum(np.median(np.abs(X[idx] - med), axis=0), 0.003)
        keep[idx[(np.abs(X[idx] - med) / (1.4826 * mad) > 3.5).any(axis=1)]] = False
        medians.append(med)
    if keep.sum() < 0.6 * len(X):
        return False, "Tracking too unstable - improve the light and keep your head still", None
    if np.ptp([m[0] for m in medians]) < MIN_GAP:
        return False, "Eyes barely moved between dots - look at each dot, keep the head still", None
    X, T = X[keep], T[keep]
    mean, std = X.mean(axis=0), np.maximum(X.std(axis=0), 1e-6)
    Z = (X - mean) / std
    phi = np.array([_terms(z) for z in Z])
    reg = 1e-2 * np.eye(phi.shape[1])
    reg[0, 0] = 0.0                                              # do not penalise the bias
    coef = np.linalg.solve(phi.T @ phi + reg, phi.T @ T)
    rms = float(np.sqrt(np.mean(np.sum((phi @ coef - T) ** 2, axis=1))))
    if rms > SCREEN_MAX_RMS:
        return False, "Pointer fit too poor (error %.0f%% of screen) - repeat with steadier head and better light" % (
            rms * 100), None
    return True, "Pointer calibration complete (typical error about %.0f%% of the screen)" % (rms * 100), {
        "mean": mean.tolist(), "std": std.tolist(), "coef": coef.tolist(), "rms": rms,
        "samples": int(keep.sum())}


class OneEuro:
    """One Euro filter: steady when the eyes rest, quick when they move (less jitter, little lag)."""

    def __init__(self, min_cutoff=1.0, beta=0.05, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * 3.14159265 * cutoff)
        return 1.0 / (1.0 + tau / max(dt, 1e-3))

    def __call__(self, value, t):
        if self.x is None:
            self.x, self.dx, self.t = value, 0.0, t
            return value
        dt = max(t - self.t, 1e-3)
        dx = (value - self.x) / dt
        self.dx += self._alpha(self.d_cutoff, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        self.x += self._alpha(cutoff, dt) * (value - self.x)
        self.t = t
        return self.x


class ScreenMapper:
    """Maps eye + head features to a point on the choices area (0..1, 0..1)."""

    def __init__(self, patient_id):
        self.patient_id = patient_id
        self.model = None
        self.load()

    def load(self):
        data = load_json(SCREEN_CALIB_FILE)
        self.model = data if data and data.get("patient_id") == self.patient_id and data.get("coef") else None

    def set(self, model):
        self.model = dict(model, patient_id=self.patient_id, saved=time.time())
        save_json(SCREEN_CALIB_FILE, self.model)

    def reset(self):
        self.model = None
        try:
            SCREEN_CALIB_FILE.unlink()
        except OSError:
            pass

    @property
    def ready(self):
        return self.model is not None and np is not None

    def predict(self, feats):
        if not self.ready or feats is None:
            return None
        z = np.clip((np.array(feats, dtype=float) - self.model["mean"]) / self.model["std"], -4, 4)
        out = np.array(_terms(z)) @ np.array(self.model["coef"])
        return float(min(max(out[0], 0.0), 1.0)), float(min(max(out[1], 0.0), 1.0))


class ScreenCalibrator:
    """Shows 9 dots one after another and records eye/head features while the patient looks at each."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.state, self.idx, self.count = "IDLE", 0, 0
        self.samples, self.phase_start, self.message, self.reported = [], 0.0, "", False

    @property
    def active(self):
        return self.state == "RUNNING"

    def start(self, now):
        self.reset()
        self.state, self.phase_start, self.message = "RUNNING", now, "Look at the red dot"

    def cancel(self):
        self.reset()
        self.message = "Pointer calibration cancelled"

    def target(self):
        return SCREEN_POINTS[self.idx] if self.active else None

    def prep_remaining(self, now):
        return max(0.0, SCREEN_PREP_SECONDS - (now - self.phase_start)) if self.active else 0.0

    def progress(self):
        if self.active:
            return (self.idx + self.count / SCREEN_SAMPLES) / len(SCREEN_POINTS)
        return 1.0 if self.state == "COMPLETE" else 0.0

    def feed(self, feats, now):
        """Returns the fitted model when the last dot is finished and the fit is good."""
        if not self.active or feats is None or now - self.phase_start < SCREEN_PREP_SECONDS:
            return None
        self.samples.append((SCREEN_POINTS[self.idx], tuple(feats)))
        self.count += 1
        if self.count < SCREEN_SAMPLES:
            return None
        self.idx, self.count, self.phase_start = self.idx + 1, 0, now
        if self.idx < len(SCREEN_POINTS):
            return None
        ok, msg, model = fit_screen_model(self.samples)
        self.message = msg
        self.state = "COMPLETE" if ok else "FAILED"
        return model if ok else None


# --------------------------------------------------------------------------- AAC engine
class AACEngine:
    """LEFT/RIGHT moves the active choice; CENTER dwell twice to select (double-dwell).
    First dwell arms the selection, then you must look away and dwell CENTER again to confirm.
    This prevents accidental selections (FR-06)."""

    def __init__(self, options, on_select):
        self.options = options
        self.index = 0
        self.on_select = on_select
        self.last_dir = "NONE"
        self.last_move = 0.0
        self.dwell_start = None
        self.dwell_count = 0           # how many dwells completed so far toward selection
        self.armed = True
        self.last_selection = None

    def move(self, step):
        self.index = (self.index + step) % len(self.options)

    def update(self, gaze, now):
        if gaze in ("LEFT", "RIGHT"):
            self.dwell_start = None
            self.dwell_count = 0       # navigating resets double-dwell progress
            self.armed = True
            if gaze != self.last_dir or now - self.last_move >= NAV_REPEAT_SECONDS:
                self.move(-1 if gaze == "LEFT" else 1)
                self.last_move = now
        elif gaze == "CENTER":
            if not self.armed:
                self.dwell_start = None
            elif self.dwell_start is None:
                self.dwell_start = now
            elif now - self.dwell_start >= DWELL_SECONDS:
                self.dwell_count += 1
                self.dwell_start = None
                if self.dwell_count >= DWELL_COUNT:
                    # Double-dwell complete: select the option
                    self.armed = False       # must look away before selecting again
                    self.dwell_count = 0
                    opt = self.options[self.index]
                    self.last_selection = {"label": opt["label"], "ts": time.time()}
                    self.on_select(opt)
                else:
                    # First dwell complete: must look away and come back for second dwell
                    self.armed = False
        else:
            self.dwell_start = None
            if self.dwell_count > 0:
                # Looked away after a partial dwell sequence: re-arm for next dwell
                self.armed = True
            else:
                self.dwell_count = 0
                self.armed = True
        self.last_dir = gaze

    def dwell_progress(self, now):
        """Returns 0.0 .. 1.0 progress across ALL required dwells (e.g. 0.5 = first dwell done of 2)."""
        base = self.dwell_count / DWELL_COUNT
        if self.dwell_start is None:
            return base
        current = min(1.0, (now - self.dwell_start) / DWELL_SECONDS) / DWELL_COUNT
        return min(1.0, base + current)


# --------------------------------------------------------------------------- speech
class Speaker(threading.Thread):
    """Local TTS on its own thread (FR-07)."""

    def __init__(self, enabled=True):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.enabled = enabled and pyttsx3 is not None
        self.last_spoken = ""
        self.ok = self.enabled
        if enabled and pyttsx3 is None:
            log.warning("pyttsx3 not installed - speech will only be printed (pip install pyttsx3)")

    def say(self, text):
        self.last_spoken = text
        print("[SPEAK] %s" % text, flush=True)
        if self.enabled:
            self.q.put(text)

    def run(self):
        if not self.enabled:
            return
        try:
            engine = pyttsx3.init()
            engine.setProperty("rate", 150)
        except Exception as e:  # noqa: BLE001
            log.error("TTS init failed: %s", e)
            self.ok = False
            return
        while True:
            text = self.q.get()
            try:
                engine.say(text)
                engine.runAndWait()
            except Exception as e:  # noqa: BLE001
                log.error("TTS error: %s", e)
                self.ok = False


# --------------------------------------------------------------------------- hardware (optional ESP32)
class HardwareController:
    """Python -> HTTP -> ESP32 (FR-14..16). Unconfigured = simulated; never blocks core AAC."""

    def __init__(self):
        self.url = os.environ.get("ESP32_URL", "").rstrip("/")
        self.state = {"light": "off", "fan": "off"}
        self.ldr = None
        self.reachable = None
        self.simulated = not self.url
        if self.url and requests is None:
            log.warning("ESP32_URL set but 'requests' missing - pip install requests")
            self.url = ""
            self.simulated = True

    def set(self, device, on):
        s = "on" if on else "off"
        if self.simulated:
            self.state[device] = s
            return True, "%s %s (simulated, no ESP32_URL)" % (device, s)
        try:
            r = requests.get(self.url + HW_PATHS[device].format(s=s), timeout=2)
            self.reachable = r.ok
            if r.ok:
                self.state[device] = s
                return True, "%s %s (ESP32 HTTP %d)" % (device, s, r.status_code)
            return False, "ESP32 returned HTTP %d" % r.status_code
        except Exception as e:  # noqa: BLE001
            self.reachable = False
            return False, "ESP32 unreachable: %s" % e.__class__.__name__

    def toggle(self, device):
        return self.set(device, self.state[device] != "on")

    def poll_ldr(self):
        if self.simulated:
            return
        try:
            r = requests.get(self.url + HW_PATHS["ldr"], timeout=2)
            self.reachable = r.ok
            if r.ok:
                try:
                    self.ldr = r.json().get("ldr")
                except ValueError:
                    self.ldr = int(r.text.strip())
        except Exception:  # noqa: BLE001
            self.reachable = False

    def start_polling(self, interval=5.0):
        def loop():
            while True:
                self.poll_ldr()
                time.sleep(interval)
        if not self.simulated:
            threading.Thread(target=loop, daemon=True).start()


# --------------------------------------------------------------------------- commands
class CommandStore:
    """pending -> processing -> completed/failed (FR-13). Success = handler actually ran."""

    def __init__(self, handler, on_update=None):
        self.handler = handler
        self.on_update = on_update
        self.items = collections.OrderedDict()
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.counter = 0

    def submit(self, ctype, payload=None, by="local", remote_key=None):
        if ctype not in ALLOWED_COMMANDS:
            raise ValueError("unsupported command: %s" % ctype)
        with self.lock:
            self.counter += 1
            cid = "cmd-%04d" % self.counter
            cmd = {"id": cid, "type": ctype, "payload": payload or {}, "by": by,
                   "state": "pending", "result": "", "created": time.time(),
                   "updated": time.time(), "remote_key": remote_key}
            self.items[cid] = cmd
            while len(self.items) > 50:
                self.items.popitem(last=False)
        self.q.put(cid)
        return dict(cmd)

    def _set(self, cmd, state, result=""):
        cmd["state"], cmd["result"], cmd["updated"] = state, result, time.time()
        if self.on_update:
            try:
                self.on_update(dict(cmd))
            except Exception as e:  # noqa: BLE001
                log.debug("command update hook failed: %s", e)

    def process_one(self, cid):
        cmd = self.items.get(cid)
        if not cmd:
            return
        self._set(cmd, "processing")
        try:
            ok, msg = self.handler(cmd)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, "handler error: %s" % e
        self._set(cmd, "completed" if ok else "failed", msg)

    def start(self):
        def loop():
            while True:
                self.process_one(self.q.get())
        threading.Thread(target=loop, daemon=True).start()

    def list(self):
        with self.lock:
            return [dict(c) for c in reversed(self.items.values())]


# --------------------------------------------------------------------------- Firebase bridge (optional, REST)
class FirebaseBridge:
    def __init__(self, rt):
        self.rt = rt
        # Defaults to the Vimal AAC project; sync stays OFF until an API key (or token) is provided.
        self.base = (os.environ.get("FIREBASE_DB_URL")
                     or "https://vimal-aac-system-default-rtdb.firebaseio.com").rstrip("/")
        self.auth = os.environ.get("FIREBASE_AUTH", "")
        # enables anonymous sign-in (matches the "auth != null" rules); same name as firebase_bridge.py also works
        self.api_key = (os.environ.get("FIREBASE_API_KEY")
                        or os.environ.get("VIMAL_FIREBASE_API_KEY", "")).strip()
        self._tok, self._tok_exp = "", 0.0
        self.enabled = bool(self.base) and (bool(self.api_key) or bool(self.auth)) and requests is not None
        if (self.api_key or self.auth) and requests is None:
            log.warning("Firebase key set but 'requests' is missing (pip install requests)")
        elif requests is not None and not self.enabled:
            log.info("Firebase sync is off: set FIREBASE_API_KEY (or VIMAL_FIREBASE_API_KEY) to turn it on")

    def _token(self):
        """Anonymous Firebase Auth ID token (from firebase_bridge.py); falls back to FIREBASE_AUTH."""
        if self.auth or not self.api_key:
            return self.auth
        if self._tok and time.time() < self._tok_exp:
            return self._tok
        try:
            r = requests.post("https://identitytoolkit.googleapis.com/v1/accounts:signUp",
                              params={"key": self.api_key}, json={"returnSecureToken": True}, timeout=5)
            r.raise_for_status()
            d = r.json()
            self._tok = d["idToken"]
            self._tok_exp = time.time() + max(int(d.get("expiresIn", 3600)) - 120, 60)
        except Exception as e:  # noqa: BLE001
            log.warning("Firebase anonymous sign-in failed: %s", e)
            self._tok, self._tok_exp = "", 0.0
        return self._tok

    def _req(self, method, path, body=None):
        token = self._token()
        params = {"auth": token} if token else None
        try:
            r = requests.request(method, "%s/%s.json" % (self.base, path), params=params,
                                 json=body, timeout=4)
            if r.status_code == 401:
                self._tok, self._tok_exp = "", 0.0      # force a fresh token next time
            return r.json() if r.ok and r.text else None
        except Exception as e:  # noqa: BLE001
            log.debug("firebase %s %s failed: %s", method, path, e)
            return None

    def push_status(self):
        """Push a status snapshot to Firebase only on actual events / state changes.
        No periodic heartbeat updates."""
        if self.enabled:
            threading.Thread(target=self._req, daemon=True,
                             args=("PUT", "patients/%s/status" % self.rt.pid, self.rt.status())).start()

    def push_event(self, ev):
        if self.enabled:
            threading.Thread(target=self._req, daemon=True,
                             args=("POST", "patients/%s/events" % self.rt.pid, ev)).start()

    def update_command(self, cmd):
        if self.enabled and cmd.get("remote_key"):
            self._req("PATCH", "patients/%s/commands/%s" % (self.rt.pid, cmd["remote_key"]),
                      {"state": cmd["state"], "result": cmd["result"], "updated": cmd["updated"]})

    def start(self):
        if not self.enabled:
            return

        # Initial baseline status sync on startup (no periodic heartbeat loop)
        self.push_status()

        def loop():
            while True:
                # Poll remote commands from caregiver only; no continuous status heartbeat
                data = self._req("GET", "patients/%s/commands" % self.rt.pid) or {}
                for key, c in (data.items() if isinstance(data, dict) else []):
                    if isinstance(c, dict) and c.get("state") == "pending" \
                            and c.get("type") in ALLOWED_COMMANDS:
                        self._req("PATCH", "patients/%s/commands/%s" % (self.rt.pid, key),
                                  {"state": "processing"})
                        self.rt.commands.submit(c["type"], c.get("payload"), by="firebase",
                                                remote_key=key)
                time.sleep(2)
        threading.Thread(target=loop, daemon=True).start()
        log.info("Firebase bridge enabled (event-driven, no heartbeat)")


# --------------------------------------------------------------------------- runtime (shared state)
class Runtime:
    def __init__(self, sim=False, tts=True):
        self.cfg = load_patient_config()
        self.pid = self.cfg["patient_id"]
        self.name = self.cfg["patient_name"]
        self.sim = sim
        self.lock = threading.RLock()
        self.calib = Calibration(self.pid)
        self.calibrator = Calibrator()
        self.screen = ScreenMapper(self.pid)
        self.screen_cal = ScreenCalibrator()
        self.pointer = None
        self._ptr_fx, self._ptr_fy = OneEuro(), OneEuro()
        self.speaker = Speaker(enabled=tts)
        self.hw = HardwareController()
        self.fb = FirebaseBridge(self)
        self.commands = CommandStore(self.execute_command, self._on_command_update)
        self.engine = AACEngine(AAC_OPTIONS, self.on_select)
        self.events = collections.deque(maxlen=200)
        self.buf = collections.deque(maxlen=SMOOTH_WINDOW)
        self.value = None
        self.gaze = "NONE"
        self._cand, self._cand_n = "NONE", 0      # debounce state for the gaze direction
        self.tracked = False
        self.camera_ok = False
        self.face_centered = False
        self.camera_error = ""
        self.last_face_ts = time.time()
        self.sos_pending = False
        self.sos_ts = 0.0
        self.last_request = {"text": "", "label": "", "ts": 0.0}
        self.sim_direction = "CENTER"
        self.frame_jpeg = None
        self.frame_lock = threading.Lock()
        self.started = time.time()

    # ---- events
    def log_event(self, etype, text, data=None, level="info"):
        ev = {"ts": time.time(), "type": etype, "text": text, "level": level,
              "patient_id": self.pid, "data": data or {}}
        self.events.appendleft(ev)
        try:
            ensure_data_dir()
            with open(EVENTS_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev) + "\n")
        except OSError:
            pass
        self.fb.push_event(ev)
        self.fb.push_status()
        return ev

    # ---- gaze step (called by the vision worker, FR-03)
    def step(self, raw, tracked, now=None, feats=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            self.tracked = tracked
            if tracked:
                self.last_face_ts = time.time()
            if not tracked:
                self.face_centered = False
                self.buf.clear()
                self.value = None
                self._cand, self._cand_n = "NONE", 0
                self.gaze = "NONE"
            elif raw is not None:
                self.buf.append(raw)
                self.value = statistics.median(self.buf)
            if self.calibrator.active:
                self.gaze = "NONE"
                profile = self.calibrator.feed(self.value, now) if tracked else None
                if profile:
                    self.calib.set(profile)
                    self.log_event("calibration", "Calibration completed", profile["means"])
                elif self.calibrator.state == "FAILED":
                    self.log_event("calibration", "Calibration failed: " + self.calibrator.message,
                                   level="warning")
            elif self.screen_cal.active:          # never let the menu react while the dots are shown
                self.gaze = "NONE"
                self.engine.dwell_start = None
            else:
                self.gaze = self._stable_gaze(
                    self.calib.classify(self.value, self.gaze) if tracked else "NONE")
                if self.calib.ready:
                    self.engine.update(self.gaze, now)
            self._update_pointer(tracked, feats, now)

    def _update_pointer(self, tracked, feats, now):
        sc = self.screen_cal
        if sc.active:
            self.pointer = None
            model = sc.feed(feats if tracked else None, now)
            if model:
                self.screen.set(model)
                self._ptr_fx.reset()
                self._ptr_fy.reset()
                self.log_event("calibration", sc.message, {"rms": model["rms"]})
            elif sc.state == "FAILED" and not sc.reported:
                sc.reported = True
                self.log_event("calibration", "Pointer calibration failed: " + sc.message, level="warning")
            return
        if not tracked:
            self.pointer = None
            self._ptr_fx.reset()
            self._ptr_fy.reset()
            return
        if feats is None or not self.screen.ready:
            return                                  # blink / bad frame: keep the last pointer position
        p = self.screen.predict(feats)
        if p is not None:
            self.pointer = (self._ptr_fx(p[0], now), self._ptr_fy(p[1], now))

    def start_screen_calibration(self):
        if self.screen_cal.active:
            return False, "pointer calibration is already running"
        if np is None:
            return False, "numpy is required (pip install numpy)"
        with self.lock:
            if self.calibrator.active:
                return False, "finish the LEFT/CENTER/RIGHT calibration first"
            self.screen_cal.start(time.monotonic())
            self.engine.dwell_start = None
        self.log_event("calibration", "Pointer calibration started")
        return True, "pointer calibration started (follow the red dot)"

    def _stable_gaze(self, candidate):
        """Accept a new direction only after STABLE_FRAMES identical frames (from gaze_tracker.py).
        Until then the previous direction is kept, so one noisy frame cannot reset the dwell timer."""
        if candidate == "NONE":
            self._cand, self._cand_n = "NONE", 0
            return "NONE"
        if candidate == self._cand:
            self._cand_n += 1
        else:
            self._cand, self._cand_n = candidate, 1
        return candidate if self._cand_n >= STABLE_FRAMES else self.gaze

    def start_calibration(self):
        with self.lock:
            self.calibrator.start(time.monotonic())
            self.engine.dwell_start = None
        self.log_event("calibration", "Calibration started")
        return True, "calibration started (LEFT -> CENTER -> RIGHT); completion is logged as an event"

    # ---- selection (FR-06/07)
    def on_select(self, opt):
        self.speaker.say(opt["speech"])
        text = caregiver_message(opt)
        with self.lock:
            self.last_request = {"text": text, "label": opt["label"], "ts": time.time()}
        if opt.get("sos"):
            self.raise_sos("gaze menu")
        else:
            self.log_event("selection", text, {"label": opt["label"]},
                           level="warning" if opt["label"] in URGENT_LABELS else "info")
        if "action" in opt:
            dev, _ = opt["action"]
            ok, msg = self.hw.toggle(dev)
            self.log_event("device", msg, {"ok": ok}, level="info" if ok else "warning")

    def raise_sos(self, source):
        with self.lock:
            self.sos_pending = True
            self.sos_ts = time.time()
        self.log_event("sos", "EMERGENCY SOS requested (%s)" % source, level="critical")

    def cancel_calibration(self):
        with self.lock:
            if self.screen_cal.active:
                self.screen_cal.cancel()
                self.pointer = None
                msg = "Pointer calibration cancelled"
            elif self.calibrator.active:
                self.calibrator.cancel()
                msg = "Calibration cancelled"
            else:
                return False, "calibration is not running"
        self.log_event("calibration", msg)
        return True, msg.lower()

    def _on_command_update(self, cmd):
        """Mirror command results to Firebase and to the activity log (receipt + execution)."""
        self.fb.update_command(cmd)
        if cmd["state"] in ("completed", "failed"):
            tail = (": " + cmd["result"]) if cmd["result"] else ""
            self.log_event("command", "%s %s%s" % (cmd["type"], cmd["state"], tail),
                           {"id": cmd["id"]},
                           level="info" if cmd["state"] == "completed" else "warning")

    # ---- commands from caregiver / firebase (FR-13)
    def execute_command(self, cmd):
        t = cmd["type"]
        if t == "calibrate":
            return self.start_calibration()
        if t == "calibrate_screen":
            return self.start_screen_calibration()
        if t == "reset_calibration":
            with self.lock:
                self.calib.reset()
                self.calibrator.reset()
            self.log_event("calibration", "Calibration profile reset")
            return True, "profile cleared"
        if t == "speak":
            text = str(cmd["payload"].get("text", "")).strip()[:200]
            if not text:
                return False, "empty text"
            self.speaker.say(text)
            if not self.speaker.ok:
                return False, "text printed only - TTS engine unavailable (pip install pyttsx3)"
            return True, "sent to the speech engine"
        if t in ("light_on", "light_off", "fan_on", "fan_off"):
            dev, s = t.split("_")
            ok, msg = self.hw.set(dev, s == "on")
            self.log_event("device", msg, {"ok": ok, "by": cmd["by"]},
                           level="info" if ok else "warning")
            return ok, msg
        if t == "cancel_calibration":
            return self.cancel_calibration()
        if t == "sos_acknowledge":
            with self.lock:
                if not self.sos_pending:
                    return False, "no SOS request is pending"
                self.sos_pending = False
            self.log_event("sos_ack", "SOS acknowledged by %s" % cmd["by"])
            return True, "SOS acknowledged"
        return False, "unsupported"

    # ---- state views
    def status(self):
        """Everything the dashboards (and the optional Firebase mirror) need."""
        with self.lock:
            cal = self.calibrator
            hw = self.hw
            if hw.simulated:
                hw_mode = "simulation"
            elif hw.reachable is False:
                hw_mode = "ESP32 unreachable"
            elif hw.reachable:
                hw_mode = "ESP32 connected"
            else:
                hw_mode = "ESP32 (not checked yet)"
            patient_alert = None
            if self.sos_pending:
                patient_alert = {
                    "level": "critical", "title": "Help request recorded",
                    "message": "Requested at %s. Waiting for a caregiver to acknowledge." %
                               time.strftime("%H:%M", time.localtime(self.sos_ts))}
            system_alert = None
            if self.camera_error:
                system_alert = {"level": "critical", "title": "Camera problem",
                                "message": self.camera_error}
            elif not self.camera_ok:
                system_alert = {"level": "warning", "title": "Camera unavailable",
                                "message": "Waiting for the webcam to deliver frames..."}
            elif not self.tracked and time.time() - self.last_face_ts > 3:
                system_alert = {"level": "warning", "title": "No face detected",
                                "message": "Face the camera about 40-70 cm away, keep your whole "
                                           "face in view and put light on your face (not behind you)."}
            elif not self.calib.ready and not cal.active:
                system_alert = {"level": "warning", "title": "Calibration required",
                                "message": "Gaze selection starts after calibration is completed."}
            esp32_status = ("simulation" if hw.simulated
                            else ("connected" if hw.reachable
                                  else ("unreachable" if hw.reachable is False
                                        else "unknown")))
            return {
                "patient_id": self.pid, "patient_name": self.name,
                "device_id": self.cfg["device_id"], "ts": time.time(),
                "last_recorded_ts": time.time(),
                "mode": "simulation" if self.sim else "camera",
                "camera_ok": self.camera_ok,
                "camera_error": self.camera_error, "face_detected": self.tracked, "face_centered": self.face_centered,
                "tracking_quality": bool(self.tracked and self.value is not None),
                "gaze": self.gaze, "calibrated": self.calib.ready,
                "calibration_required": not self.calib.ready,
                "screen_calibrated": self.screen.ready,
                "calibration_active": cal.active, "calibration_state": cal.state,
                "calibration_step": cal.state if cal.active else "",
                "calibration_counts": {d: len(cal.samples[d]) for d in cal.SEQ},
                "active_option": self.engine.options[self.engine.index]["label"],
                "last_selection": self.engine.last_selection,
                "patient_request": self.last_request["text"],
                "patient_request_ts": self.last_request["ts"],
                "last_message": self.speaker.last_spoken, "tts_ok": self.speaker.ok,
                "voice": {"available": self.speaker.ok, "last_text": self.speaker.last_spoken},
                "hardware_mode": hw_mode,
                "esp32_status": esp32_status,
                "devices": {"light": hw.state["light"], "fan": hw.state["fan"],
                            "ldr": hw.ldr, "esp32_reachable": hw.reachable,
                            "simulated": hw.simulated},
                "sos_pending": self.sos_pending,
                "sos_ts": self.sos_ts,
                "patient_alert": patient_alert, "system_alert": system_alert,
            }

    def patient_view(self):
        now = time.monotonic()
        view = self.status()
        with self.lock:
            e = self.engine
            cal = self.calibrator
            view.update({
                "options": [{"label": o["label"], "category": o.get("category", ""),
                             "phrase": o["speech"]} for o in e.options],
                "index": e.index, "dwell": e.dwell_progress(now),
                "calibration": {"state": cal.state, "message": cal.message,
                                "progress": cal.progress(), "prep": cal.prep_remaining(now)},
                "sim": self.sim, "sim_direction": self.sim_direction,
                "pointer": list(self.pointer) if self.pointer else None,
                "screen_cal": {"active": self.screen_cal.active, "state": self.screen_cal.state,
                               "message": self.screen_cal.message, "progress": self.screen_cal.progress(),
                               "prep": self.screen_cal.prep_remaining(now),
                               "point": min(self.screen_cal.idx + 1, len(SCREEN_POINTS)),
                               "points": len(SCREEN_POINTS),
                               "target": list(self.screen_cal.target() or []) or None},
            })
        return view


# --------------------------------------------------------------------------- vision (FR-01..03)
R_EYE = {"outer": 33, "inner": 133, "iris": 468, "top": 159, "bottom": 145}
L_EYE = {"outer": 263, "inner": 362, "iris": 473, "top": 386, "bottom": 374}


def eye_metrics(lm, idx):
    """Returns (horizontal iris ratio 0..1 in image space, openness)."""
    xs = (lm[idx["outer"]].x, lm[idx["inner"]].x)
    lo, hi = min(xs), max(xs)
    width = max(hi - lo, 1e-6)
    ratio = (lm[idx["iris"]].x - lo) / width
    openness = abs(lm[idx["top"]].y - lm[idx["bottom"]].y) / width
    return ratio, openness


IRIS_R = (468, 469, 470, 471, 472)
IRIS_L = (473, 474, 475, 476, 477)


def _eye_geom(lm, idx, iris_ids):
    xs = (lm[idx["outer"]].x, lm[idx["inner"]].x)
    lo, hi = min(xs), max(xs)
    width = max(hi - lo, 1e-6)
    ix = sum(lm[i].x for i in iris_ids) / len(iris_ids)       # mean of centre + 4 ring points: less jitter
    iy = sum(lm[i].y for i in iris_ids) / len(iris_ids)
    mid_lid = (lm[idx["top"]].y + lm[idx["bottom"]].y) / 2
    return (ix - lo) / width, (iy - mid_lid) / width, abs(lm[idx["top"]].y - lm[idx["bottom"]].y) / width


def eye_features(lm):
    """One frame -> dict with hx (horizontal iris ratio), vy (vertical), yaw/pitch (head turn),
    open (smaller eyelid opening) and disagree (|left-eye ratio - right-eye ratio|)."""
    h1, v1, o1 = _eye_geom(lm, R_EYE, IRIS_R)
    h2, v2, o2 = _eye_geom(lm, L_EYE, IRIS_L)
    span = max(abs(lm[R_EYE["outer"]].x - lm[L_EYE["outer"]].x), 1e-6)
    mid_x = (lm[R_EYE["outer"]].x + lm[L_EYE["outer"]].x) / 2
    mid_y = (lm[R_EYE["outer"]].y + lm[L_EYE["outer"]].y) / 2
    return {"hx": (h1 + h2) / 2, "vy": (v1 + v2) / 2,
            "yaw": (lm[1].x - mid_x) / span, "pitch": (lm[1].y - mid_y) / span,
            "open": min(o1, o2), "disagree": abs(h1 - h2)}


class LowLightEnhancer:
    """CLAHE on the lightness channel only, so colours stay natural (from image_enhancement.py)."""

    def __init__(self, clip_limit=CLAHE_CLIP, tile_grid_size=CLAHE_GRID):
        self.clahe = cv2.createCLAHE(clipLimit=float(clip_limit), tileGridSize=tuple(tile_grid_size))

    def apply(self, frame):
        if frame is None or frame.size == 0:
            return frame
        light, a, b = cv2.split(cv2.cvtColor(frame, cv2.COLOR_BGR2LAB))
        light = self.clahe.apply(light)
        return cv2.cvtColor(cv2.merge((light, a, b)), cv2.COLOR_LAB2BGR)


def _backends():
    if sys.platform.startswith("win"):     # DirectShow is the most reliable on Windows
        return [("DSHOW", cv2.CAP_DSHOW), ("MSMF", cv2.CAP_MSMF), ("ANY", cv2.CAP_ANY)]
    return [("ANY", cv2.CAP_ANY)]


def open_camera(preferred=0, scan_others=True):
    """Try the preferred index with every backend, then other indices. Returns a capture that
    really delivers frames, or None."""
    indices = [preferred] + ([i for i in range(4) if i != preferred] if scan_others else [])
    for idx in indices:
        for name, be in _backends():
            cap = cv2.VideoCapture(idx, be)
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    log.info("Camera opened: index %d, backend %s", idx, name)
                    return cap
            cap.release()
    return None


CAMERA_HELP = ("Cannot open the webcam. Close other apps that use it (Zoom, Teams, Camera app, "
               "another Python window), check Windows Settings > Privacy > Camera, or try "
               "--camera 1. Run 'python aac_system.py --list-cameras' to see what works.")


class VisionWorker(threading.Thread):
    def __init__(self, rt, camera_index=0, enhance=True):
        super().__init__(daemon=True)
        self.rt = rt
        self.camera_index = camera_index
        self.enhance = enhance and os.environ.get("ET_CLAHE", "1") != "0"

    def _publish(self, frame):
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            with self.rt.frame_lock:
                self.rt.frame_jpeg = buf.tobytes()

    def run_sim(self):
        base = {"LEFT": 0.35, "CENTER": 0.50, "RIGHT": 0.65}
        self.rt.camera_ok = True
        while True:
            d = self.rt.sim_direction
            if d == "NONE":
                self.rt.step(None, False)
            else:
                self.rt.face_centered = True
                self.rt.step(base[d] + random.uniform(-0.01, 0.01), True)
            time.sleep(0.05)

    def _fail(self, message):
        self.rt.camera_ok = False
        self.rt.camera_error = message
        log.error(message)

    def run(self):
        try:
            if self.rt.sim:
                return self.run_sim()
            self.run_camera()
        except Exception as e:  # noqa: BLE001
            self._fail("Vision thread stopped: %s: %s" % (e.__class__.__name__, e))
            log.exception("Vision thread crashed")

    def run_camera(self):
        if cv2 is None:
            return self._fail("OpenCV is not installed. Run: pip install opencv-python")
        if mp is None:
            return self._fail("MediaPipe is not installed. Run: pip install mediapipe "
                              "(needs Python 3.9 - 3.12)")
        if not hasattr(mp, "solutions"):
            return self._fail("This MediaPipe version has no face-mesh API. Use Python 3.11/3.12 "
                              "and run: pip install mediapipe==0.10.14")
        mesh = mp.solutions.face_mesh.FaceMesh(max_num_faces=1, refine_landmarks=True,
                                               min_detection_confidence=0.5,
                                               min_tracking_confidence=0.5)
        enhancer = LowLightEnhancer() if self.enhance else None
        cap, misses = None, 0
        while True:
            if cap is None:
                cap = open_camera(self.camera_index)
                if cap is None:
                    self._fail(CAMERA_HELP)
                    time.sleep(3)          # keep retrying: recovers once the camera is free
                    continue
                self.rt.camera_error = ""
                log.info("Camera started")
            ok, frame = cap.read()
            if not ok or frame is None:
                misses += 1
                self.rt.camera_ok = False
                if misses > 30:
                    cap.release()
                    cap, misses = None, 0
                    self.rt.camera_error = "Camera stopped delivering frames - reconnecting."
                time.sleep(0.1)
                continue
            misses = 0
            self.rt.camera_ok = True
            frame = cv2.flip(frame, 1)          # mirror: image-right == patient's right
            if enhancer is not None:            # CLAHE: helps in dim rooms
                frame = enhancer.apply(frame)
            res = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            raw, tracked, feats = None, False, None
            if res.multi_face_landmarks:
                lm = res.multi_face_landmarks[0].landmark
                eye_span = abs(lm[R_EYE["outer"]].x - lm[L_EYE["outer"]].x)
                if len(lm) > 477 and eye_span >= MIN_EYE_SPAN:     # too small = face too far away
                    tracked = True
                    self.rt.face_centered = 0.25 < lm[1].x < 0.75 and 0.2 < lm[1].y < 0.8
                    ef = eye_features(lm)
                    if ef["open"] >= BLINK_EAR and ef["disagree"] <= MAX_EYE_DISAGREE:   # skip blinks / bad frames
                        raw = ef["hx"]
                        feats = (ef["hx"], ef["vy"], ef["yaw"], ef["pitch"])
                    h, w = frame.shape[:2]
                    for i in (R_EYE["iris"], L_EYE["iris"]):
                        cv2.circle(frame, (int(lm[i].x * w), int(lm[i].y * h)), 3, (0, 255, 0), -1)
            self.rt.step(raw, tracked, feats=feats)
            cv2.putText(frame, "%s  v=%s" % (self.rt.gaze if tracked else "NO FACE",
                                             "-" if self.rt.value is None else "%.3f" % self.rt.value),
                        (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
            self._publish(frame)


def list_cameras():
    """python aac_system.py --list-cameras"""
    if cv2 is None:
        return print("OpenCV is not installed:  pip install opencv-python")
    print("Probing camera indexes 0-4 ...")
    found = False
    for idx in range(5):
        for name, be in _backends():
            cap = cv2.VideoCapture(idx, be)
            state = "cannot open"
            if cap.isOpened():
                ok, _ = cap.read()
                state = "WORKS (use --camera %d)" % idx if ok else "opens but gives no frames"
                found = found or ok
            cap.release()
            print("  index %d  %-5s  %s" % (idx, name, state))
    if not found:
        print("\nNo working camera found. " + CAMERA_HELP)


def test_camera(index):
    """python aac_system.py --test-camera : shows what the face tracker sees, in a window."""
    if cv2 is None or mp is None or not hasattr(mp, "solutions"):
        return print("Needs: pip install opencv-python mediapipe==0.10.14 (Python 3.11/3.12)")
    cap = open_camera(index)
    if cap is None:
        return print(CAMERA_HELP)
    mesh = mp.solutions.face_mesh.FaceMesh(max_num_faces=1, refine_landmarks=True)
    print("Camera window open. Look at the camera; press Q in the window to quit.")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)
            res = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            msg, colour = "NO FACE - move closer, add light on your face", (0, 0, 255)
            if res.multi_face_landmarks and len(res.multi_face_landmarks[0].landmark) > 477:
                lm = res.multi_face_landmarks[0].landmark
                r1, o1 = eye_metrics(lm, R_EYE)
                r2, o2 = eye_metrics(lm, L_EYE)
                msg = "FACE OK  gaze=%.3f  eyes %s" % ((r1 + r2) / 2,
                                                       "open" if min(o1, o2) >= BLINK_EAR else "closed")
                colour = (0, 200, 0)
                h, w = frame.shape[:2]
                for i in (R_EYE["iris"], L_EYE["iris"]):
                    cv2.circle(frame, (int(lm[i].x * w), int(lm[i].y * h)), 3, (0, 255, 0), -1)
            cv2.putText(frame, msg, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
            cv2.imshow("AAC camera test (Q to quit)", frame)
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
    except cv2.error as e:
        print("Cannot show a window (%s). Install the full package: pip uninstall opencv-python-headless "
              "&& pip install opencv-python" % str(e).splitlines()[0])
    finally:
        cap.release()
        try:
            cv2.destroyAllWindows()
        except cv2.error:
            pass


# --------------------------------------------------------------------------- web pages
# Look and feel follows the supplied style.css / caregiver.css (inlined, so this stays one file).
PATIENT_CSS = r"""/* Controls the design of the patient interface.
   Handles layout, colours, buttons, camera panel, and screen sizing. */

/* Patient terminal styles. */
:root{--ink:#1f2933;--muted:#687585;--line:#dce2e8;--paper:#fff;--page:#f4f6f7;--accent:#275d8f;--accent-soft:#eef5fa;--success:#2f7653;--warning:#8a641e;--warning-soft:#fff8e8;--danger:#a52d2d;--danger-soft:#fff1f1}*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font-family:"Segoe UI",Arial,sans-serif;line-height:1.45}button{font:inherit}.topbar{min-height:72px;padding:13px 34px;background:var(--paper);border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center}.brand{display:flex;align-items:center;gap:12px}.brand-mark{width:42px;height:42px;display:grid;place-items:center;border:1px solid #bcc9d4;color:var(--accent);font-size:11px;font-weight:800}.eyebrow,.section-kicker{font-size:10px;font-weight:800;letter-spacing:1.7px;color:var(--muted)}.topbar h1{margin:1px 0;font-size:20px;font-weight:650}.system-state{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px}.system-state span:first-child{width:8px;height:8px;border-radius:50%;background:var(--success)}.system-state .bad{background:var(--danger)}.page{max-width:1240px;margin:auto;padding:30px 24px 50px}.welcome{display:flex;justify-content:space-between;gap:25px;align-items:end;margin-bottom:18px}.welcome h2{margin:4px 0;font-size:29px;font-weight:650}.welcome p{margin:0;color:var(--muted);font-size:14px}.gaze-card{min-width:130px;padding:12px 15px;border:1px solid var(--line);background:var(--paper)}.gaze-card span{display:block;color:var(--muted);font-size:9px;text-transform:uppercase;letter-spacing:1px}.gaze-card strong{font-size:18px;color:var(--accent)}.alert{padding:13px 16px;margin-bottom:12px;border-left:4px solid var(--warning);background:var(--warning-soft);display:flex;gap:12px;align-items:baseline;font-size:12px}.alert strong{font-size:12px}.alert.critical{border-left-color:var(--danger);background:var(--danger-soft);color:#762020}.patient-grid{display:grid;grid-template-columns:1.05fr 1fr;gap:15px}.panel{background:var(--paper);border:1px solid var(--line);padding:20px}.panel-title{display:flex;justify-content:space-between;gap:12px;align-items:start;margin-bottom:15px}.panel-title>div{display:flex;gap:9px;align-items:center}.panel h3{margin:0;font-size:16px;font-weight:650}.number{font-size:9px;letter-spacing:1px;color:#8b96a1}.instruction,.live-label{font-size:9px;font-weight:800;letter-spacing:.8px;color:var(--muted)}.live-label{color:var(--success)}.camera-wrap{aspect-ratio:16/10;background:#171b20;border:1px solid #2c333b;overflow:hidden}.camera-wrap img{width:100%;height:100%;object-fit:cover;display:block}.tracking-row{display:grid;grid-template-columns:1fr 1fr;border:1px solid var(--line);border-top:0}.tracking-row span{padding:9px 11px;color:var(--muted);font-size:10px;border-right:1px solid var(--line)}.tracking-row span:last-child{border:0}.tracking-row strong{color:var(--ink);display:block;font-size:12px}.tracking-row .good{color:var(--success)}.tracking-row .warn{color:var(--warning)}.dwell-area{margin-top:14px}.metric-row{display:flex;justify-content:space-between;color:var(--muted);font-size:11px}.progress{height:8px;background:#e7ebef;margin-top:6px;overflow:hidden}.progress div{height:100%;width:0;background:var(--accent);transition:width .08s}.options{display:grid;grid-template-columns:1fr 1fr;gap:8px}.option{min-height:72px;padding:13px;border:1px solid var(--line);background:#fff;position:relative}.option strong{display:block;font-size:15px}.option small{display:block;color:var(--muted);font-size:10px;margin-top:3px}.option.active{border:2px solid var(--accent);background:var(--accent-soft);padding:12px}.target{position:absolute;right:10px;top:9px;font-size:8px;color:var(--accent);font-weight:800}.spoken-box{margin-top:12px;padding:12px 14px;background:#f7f8f9;border-left:3px solid var(--accent)}.spoken-box span{font-size:10px;color:var(--muted);display:block}.spoken-box strong{display:block;margin-top:3px;font-size:16px}.support-panel{grid-column:1/-1}.support-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.support-action{border:1px solid var(--line);background:#fff;text-align:left;padding:15px;cursor:pointer}.support-action span{display:block;font-size:13px;font-weight:650}.support-action strong{display:block;margin-top:5px;color:var(--muted);font-size:11px}.support-action:hover{border-color:#aebbc7}.small-status{margin-top:10px;padding:9px 11px;border:1px solid var(--line);display:flex;justify-content:space-between;font-size:10px}.small-status span{color:var(--muted)}.sos{width:100%;margin-top:10px;padding:14px;border:1px solid var(--danger);background:#fff;color:var(--danger);font-weight:800;cursor:pointer}.sos:hover{background:var(--danger-soft)}@media(max-width:850px){.topbar{padding:12px 18px}.page{padding:22px 14px 40px}.patient-grid{grid-template-columns:1fr}.support-panel{grid-column:auto}}@media(max-width:520px){.welcome{flex-direction:column;align-items:stretch}.gaze-card{width:100%}.options,.support-grid{grid-template-columns:1fr}.topbar h1{font-size:17px}}

.tracking-summary{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:16px 0}.tracking-summary>div{padding:14px 16px;border:1px solid var(--line);background:#faf9f6}.tracking-summary span,.tracking-summary strong{display:block}.tracking-summary span{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#70756f}.tracking-summary strong{margin-top:5px;font-size:16px}.helper{margin:12px 0 0;color:#666b65;font-size:13px;line-height:1.5}.calibration-note{display:grid;gap:4px;margin-top:16px;padding:14px 16px;border-left:3px solid #7d8b78;background:#f3f5f0}.calibration-note strong{font-size:14px}.calibration-note span{font-size:13px;color:#60655f}.support-copy{color:#5f655f;line-height:1.55}.small-status{margin-top:14px}
.device-summary{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}.device-summary>div{padding:13px 14px;border:1px solid var(--line);background:#fafafa}.device-summary span{display:block;color:var(--muted);font-size:10px;text-transform:uppercase;letter-spacing:.08em}.device-summary strong{display:block;margin-top:4px;font-size:16px}@media(max-width:520px){.device-summary{grid-template-columns:1fr}}
.gaze-card small{display:block;margin-top:4px;color:var(--muted);font-size:10px}.option-category{font-size:8px;letter-spacing:1px;text-transform:uppercase;color:var(--muted);font-weight:800;margin-bottom:5px}.option.active .option-category{color:var(--accent)}.option.active{box-shadow:inset 3px 0 0 var(--accent)}.options{max-height:560px;overflow:auto;padding-right:2px}.options::-webkit-scrollbar{width:6px}.options::-webkit-scrollbar-thumb{background:#cbd3da}.support-panel .device-summary{margin-bottom:12px}.support-panel .sos{margin-top:2px}

/* Patient terminal: fixed-screen, no manual scrolling required. */
html,body{width:100%;height:100%;overflow:hidden}
body{min-height:100dvh}
.topbar{height:72px;min-height:72px}
.page{height:calc(100dvh - 72px);max-width:1440px;padding:18px 22px 20px;display:flex;flex-direction:column;overflow:hidden}
.welcome{flex:0 0 auto;margin-bottom:12px;align-items:center}
.welcome h2{font-size:clamp(22px,2.2vw,29px)}
.welcome p{font-size:clamp(12px,1vw,14px)}
.patient-grid{flex:1 1 auto;min-height:0;display:grid;grid-template-columns:minmax(210px,.78fr) minmax(390px,1.5fr) minmax(210px,.78fr);grid-template-rows:minmax(0,1fr);gap:12px}
.panel{min-height:0;padding:16px;overflow:hidden}
.camera-panel,.communication-panel,.support-panel{grid-column:auto;grid-row:1}
.camera-panel{display:flex;flex-direction:column}
.communication-panel{display:flex;flex-direction:column}
.support-panel{display:flex;flex-direction:column}
.tracking-summary{margin:10px 0;gap:8px}
.tracking-summary>div{padding:10px 11px}
.tracking-summary strong{font-size:14px}
.dwell-area{margin-top:8px}
.helper{font-size:11px;line-height:1.4;margin:9px 0 0}
.calibration-note{margin-top:10px;padding:10px 12px}
.calibration-note strong{font-size:12px}
.calibration-note span{font-size:11px}
.communication-panel .panel-title{flex:0 0 auto;margin-bottom:10px}
.options{flex:1 1 auto;min-height:0;max-height:none;overflow:hidden;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));grid-template-rows:repeat(7,minmax(0,1fr));gap:6px;padding:0}
.option{min-height:0;height:auto;padding:8px 10px;display:flex;flex-direction:column;justify-content:center}
.option.active{padding:7px 9px}
.option-category{font-size:7px;margin-bottom:2px}
.option strong{font-size:clamp(11px,1vw,14px);line-height:1.15}
.option small{font-size:9px;line-height:1.15;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.target{right:7px;top:6px;font-size:7px}
.spoken-box{flex:0 0 auto;margin-top:8px;padding:9px 11px}
.spoken-box span{font-size:9px}
.spoken-box strong{font-size:13px}
.support-copy{font-size:11px;line-height:1.45;margin:0 0 9px}
.device-summary{margin-top:auto;margin-bottom:10px}
.device-summary>div{padding:10px 11px}
.device-summary span{font-size:9px}
.device-summary strong{font-size:15px}
.sos{margin-top:0;padding:12px;font-size:12px}
.alert{flex:0 0 auto;margin-bottom:8px;padding:9px 12px;font-size:11px}
@media (max-height:800px){
  .topbar{height:64px;min-height:64px}
  .page{height:calc(100dvh - 64px);padding:12px 16px 14px}
  .welcome{margin-bottom:8px}
  .welcome h2{font-size:22px}
  .welcome p{font-size:11px}
  .patient-grid{gap:9px}
  .panel{padding:12px}
  .panel-title{margin-bottom:9px}
  .panel h3{font-size:14px}
  .number{font-size:8px}
  .instruction,.live-label{font-size:8px}
  .tracking-summary>div{padding:8px 9px}
  .tracking-summary strong{font-size:12px}
  .option{padding:6px 8px}
  .option.active{padding:5px 7px}
  .option strong{font-size:11px}
  .option small{font-size:8px}
  .spoken-box strong{font-size:12px}
  .support-copy{font-size:10px}
}
@media (max-width:1050px){
  .patient-grid{grid-template-columns:minmax(185px,.7fr) minmax(330px,1.35fr) minmax(185px,.7fr);gap:9px}
  .page{padding-left:14px;padding-right:14px}
}
@media (max-width:850px){
  html,body{overflow:auto}
  .page{height:auto;min-height:100dvh;overflow:visible}
  .patient-grid{grid-template-columns:1fr;grid-template-rows:auto}
  .camera-panel,.communication-panel,.support-panel{grid-column:1;grid-row:auto}
  .options{grid-template-columns:repeat(3,minmax(0,1fr));grid-template-rows:repeat(7,minmax(0,1fr));max-height:none;overflow:hidden}
}
.tracking-summary{grid-template-columns:repeat(3,minmax(0,1fr))}@media(max-width:520px){.tracking-summary{grid-template-columns:1fr 1fr}}
/* Keep the camera feed clear and make feed failures obvious. */
.camera-wrap{position:relative;min-height:0;flex:1 1 auto}
.camera-wrap img{background:#171b20}
.camera-feed-error{position:absolute;inset:0;display:grid;place-items:center;padding:18px;text-align:center;background:rgba(23,27,32,.92);color:#fff;font-size:11px}
.camera-feed-error[hidden]{display:none}
@media(max-width:850px){.camera-wrap{min-height:240px;flex:none}}
"""

CAREGIVER_CSS = r"""/* Controls the design of the caregiver dashboard.
   Handles its layout, cards, buttons, alerts, and responsive view. */

/* Caregiver dashboard styles. */
:root{--ink:#1f2933;--muted:#687585;--line:#dce2e8;--paper:#fff;--page:#f4f6f7;--accent:#275d8f;--accent-soft:#eef5fa;--success:#2f7653;--warning:#8a641e;--warning-soft:#fff8e8;--danger:#a52d2d;--danger-soft:#fff1f1}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font-family:"Segoe UI",Arial,sans-serif;line-height:1.45}button{font:inherit}.topbar{min-height:72px;padding:13px 34px;background:var(--paper);border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center}.brand{display:flex;gap:12px;align-items:center}.brand-mark{width:42px;height:42px;display:grid;place-items:center;border:1px solid #bcc9d4;color:var(--accent);font-size:11px;font-weight:800}.eyebrow,.section-kicker{font-size:10px;font-weight:800;letter-spacing:1.7px;color:var(--muted)}.topbar h1{margin:1px 0;font-size:20px;font-weight:650}.system-state{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px}.system-state span:first-child{width:8px;height:8px;border-radius:50%;background:var(--success)}.system-state .bad{background:var(--danger)}.page{max-width:1160px;margin:auto;padding:30px 24px 50px}.intro{display:flex;justify-content:space-between;align-items:end;gap:20px;margin-bottom:18px}.intro h2{margin:4px 0;font-size:28px;font-weight:650}.intro p{margin:0;color:var(--muted);font-size:14px}.patient-chip{padding:11px 15px;border:1px solid var(--line);background:var(--paper);min-width:130px}.patient-chip span{display:block;color:var(--muted);font-size:9px;text-transform:uppercase;letter-spacing:1px}.patient-chip strong{font-size:14px}.alert{padding:13px 16px;margin-bottom:12px;border-left:4px solid var(--warning);background:var(--warning-soft);display:flex;gap:12px;align-items:baseline;font-size:12px}.alert strong{font-size:12px}.alert.critical{border-left-color:var(--danger);background:var(--danger-soft);color:#762020}.caregiver-grid{display:grid;grid-template-columns:1.25fr 1fr;gap:15px}.panel{background:var(--paper);border:1px solid var(--line);padding:20px}.panel-title{display:flex;justify-content:space-between;align-items:start;gap:12px;margin-bottom:15px}.panel-title>div{display:flex;gap:9px;align-items:center}.panel h3{margin:0;font-size:16px;font-weight:650}.number{font-size:9px;color:#8b96a1;letter-spacing:1px}.instruction{font-size:9px;font-weight:800;letter-spacing:.8px;color:var(--muted)}.large-message{min-height:125px;padding:20px;background:var(--accent-soft);border-left:4px solid var(--accent);display:flex;align-items:center;font-size:25px;font-weight:650}.summary-grid{display:grid;grid-template-columns:repeat(3,1fr);border:1px solid var(--line);border-top:0}.summary-grid div{padding:10px;border-right:1px solid var(--line)}.summary-grid div:last-child{border:0}.summary-grid span,.check-row span{display:block;color:var(--muted);font-size:10px}.summary-grid strong{font-size:12px}.check-row{display:flex;justify-content:space-between;padding:11px 0;border-bottom:1px solid var(--line);font-size:12px}.check-row:last-child{border:0}.check-row strong{font-weight:650}.muted{color:var(--muted);font-size:12px}.setup-actions{display:flex;gap:8px}.primary,.secondary{padding:10px 14px;cursor:pointer;font-weight:650}.primary{background:var(--accent);color:#fff;border:1px solid var(--accent)}.secondary{background:#fff;color:var(--ink);border:1px solid var(--line)}button:disabled{opacity:.45;cursor:not-allowed}.calibration-progress{margin-top:12px;padding:10px 12px;background:#f7f8f9;border:1px solid var(--line);display:flex;justify-content:space-between;font-size:11px}.device-grid{display:grid;grid-template-columns:1fr 1fr;gap:9px}.device{padding:15px;border:1px solid var(--line);background:#fff;text-align:left;cursor:pointer}.device span{display:block;font-size:13px;font-weight:650}.device strong{display:block;color:var(--muted);margin-top:4px;font-size:11px}.device:hover{border-color:#aebbc7}.ambient{margin-top:9px;border:1px solid var(--line);padding:9px 11px;display:flex;justify-content:space-between;font-size:10px}.ambient span{color:var(--muted)}.history{grid-column:1/-1}.events{display:flex;flex-direction:column;gap:6px;max-height:330px;overflow:auto}.event{padding:10px 12px;background:#f7f8f9;border-left:2px solid #b7c1cb;display:flex;justify-content:space-between;gap:12px;font-size:11px}.event time{color:#8b96a1;white-space:nowrap}.event.danger{border-left-color:var(--danger);background:var(--danger-soft)}.event.warning{border-left-color:var(--warning);background:var(--warning-soft)}.empty{color:#8b96a1;font-size:11px;padding:10px 0}@media(max-width:800px){.topbar{padding:12px 18px}.page{padding:22px 14px 40px}.caregiver-grid{grid-template-columns:1fr}.history{grid-column:auto}}@media(max-width:520px){.intro{flex-direction:column;align-items:stretch}.patient-chip{width:100%}.summary-grid{grid-template-columns:1fr}.summary-grid div{border-right:0;border-bottom:1px solid var(--line)}.device-grid{grid-template-columns:1fr}.topbar h1{font-size:17px}}
.modal{position:fixed;inset:0;background:rgba(18,24,30,.38);display:grid;place-items:center;padding:20px;z-index:20}.modal[hidden]{display:none}.modal-card{width:min(760px,100%);max-height:80vh;overflow:auto;background:#fff;border:1px solid var(--line);padding:22px}.modal-head{display:flex;justify-content:space-between;align-items:start}.modal-head h3{margin:3px 0 0;font-size:20px}.close{border:1px solid var(--line);background:#fff;padding:8px 12px;cursor:pointer}.log-list{max-height:55vh;margin-top:12px}
.automation-toggle{margin-top:10px;width:100%;text-align:left}
.panel-actions{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.compact{padding:7px 9px;font-size:10px}.badge{display:inline-grid;place-items:center;min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:var(--danger);color:#fff;font-size:10px;font-weight:800}.notifications-panel{min-height:250px}.notification-list{max-height:285px}.event{align-items:center}.event-action{margin-left:auto;padding:5px 8px;border:1px solid var(--danger);background:#fff;color:var(--danger);font-size:9px;font-weight:700;cursor:pointer}.event-action:hover{background:var(--danger-soft)}.full-width{width:100%;margin-top:9px;text-align:left}.notifications-panel .panel-title{align-items:center}.notifications-panel .panel-title>div:first-child{align-items:center}.history .events{max-height:290px}@media(max-width:900px){.panel-actions{width:100%}.notifications-panel .panel-actions{width:auto}}@media(max-width:520px){.panel-actions{width:100%}.notifications-panel .panel-actions{width:100%}.compact{flex:1}}
/* Dashboard layout: keep live view, communication, and patient status together. */
.caregiver-grid{grid-template-columns:minmax(280px,1.15fr) minmax(300px,1.1fr) minmax(230px,.8fr);align-items:start}
.live-feed-panel,.communication-status-panel,.patient-status-panel{min-height:360px}
.caregiver-camera{position:relative;aspect-ratio:16/10;background:#171b20;border:1px solid #2c333b;overflow:hidden}
.caregiver-camera img{width:100%;height:100%;display:block;object-fit:cover}
.camera-note{display:flex;justify-content:space-between;gap:10px;padding:9px 11px;border:1px solid var(--line);border-top:0;font-size:10px;color:var(--muted)}
.camera-note span:first-child{font-weight:700;color:var(--ink)}
.camera-feed-error{position:absolute;inset:0;display:grid;place-items:center;padding:20px;text-align:center;background:#171b20;color:#fff;font-size:12px}
.live-feed-panel .camera-feed-error[hidden]{display:none}
.live-feed-panel{grid-column:auto}
.communication-status-panel .large-message{min-height:150px}
.patient-status-panel .check-row:last-child{border-bottom:0}
.notifications-panel,.history{grid-column:1/-1}
@media(max-width:1000px){
  .caregiver-grid{grid-template-columns:1fr 1fr}
  .live-feed-panel{grid-column:1}
  .communication-status-panel{grid-column:2}
  .patient-status-panel{grid-column:1/-1}
}
@media(max-width:700px){
  .caregiver-grid{grid-template-columns:1fr}
  .live-feed-panel,.communication-status-panel,.patient-status-panel,.notifications-panel,.history{grid-column:auto}
  .live-feed-panel,.communication-status-panel,.patient-status-panel{min-height:auto}
}
"""

PATIENT_EXTRA_CSS = r"""
.secondary,.primary{padding:9px 14px;cursor:pointer;font-weight:650;border:1px solid var(--line);background:#fff;color:var(--ink)}
.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.compact{padding:6px 10px;font-size:11px}
button:disabled{opacity:.45;cursor:not-allowed}
.tracking-summary .good{color:var(--success)}.tracking-summary .warn{color:var(--warning)}
.camera-actions{flex:0 0 auto;display:flex;gap:8px;align-items:center;margin-top:8px}
.sim-hint{margin:6px 0 0;padding:7px 10px;border-left:3px solid var(--warning);background:var(--warning-soft);font-size:11px;color:var(--ink)}
.sim-hint[hidden]{display:none}
.cal-overlay{position:fixed;inset:0;background:rgba(18,24,30,.5);display:grid;place-items:center;padding:20px;z-index:30}
.cal-overlay[hidden]{display:none}
.cal-card{width:min(560px,100%);background:#fff;border:1px solid var(--line);padding:28px;text-align:center}
.cal-card h2{margin:6px 0 4px;font-size:34px;font-weight:650}
.cal-card p{margin:0 0 16px;color:var(--muted);font-size:15px}
.cal-card .progress{height:12px;margin:0 0 18px}
.cal-card button[hidden]{display:none}
"""

CAREGIVER_EXTRA_CSS = r"""
.who{margin-left:16px;font-size:12px;color:var(--muted)}.who a{color:var(--accent);margin-left:8px}
.system-state{flex-wrap:wrap;justify-content:flex-end}
.panel>.primary{margin-top:10px}
#voice-result{min-height:16px}
"""

PATIENT_TMPL = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ET AAC - Patient</title>
  <style>__CSS__</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <div class="brand-mark">AAC</div>
    <div>
      <div class="eyebrow">ET AAC</div>
      <h1>Patient communication</h1>
    </div>
  </div>
  <div class="system-state"><span id="status-dot"></span><span id="system-status">Starting</span></div>
</header>

<main class="page">
  <section class="welcome">
    <div>
      <div class="section-kicker" id="kicker">PATIENT</div>
      <h2>Choose what you need</h2>
      <p>Look left or right to move. Hold your gaze in the centre for two seconds to select.</p>
      <p id="sim-hint" class="sim-hint" hidden></p>
    </div>
    <div class="gaze-card">
      <span>Current gaze</span>
      <strong id="direction">WAITING</strong>
      <small id="option-count">-</small>
    </div>
  </section>

  <div id="patient-alert" class="alert patient-alert" hidden></div>
  <div id="system-alert" class="alert system-alert" hidden></div>

  <div class="patient-grid">
    <section class="panel camera-panel">
      <div class="panel-title">
        <div><span class="number">01</span><h3>Eye control</h3></div>
        <span class="live-label">LIVE CAMERA</span>
      </div>
      <div class="camera-wrap">
        <img id="patient-camera" src="/video_feed" alt="Live patient camera feed">
        <div id="camera-feed-error" class="camera-feed-error" hidden>Camera preview unavailable (not shown in simulation mode).</div>
      </div>
      <div class="tracking-summary">
        <div><span>Face</span><strong id="face-state">Checking</strong></div>
        <div><span>Position</span><strong id="head-state">Checking</strong></div>
        <div><span>Eye tracking</span><strong id="tracking-state">Checking</strong></div>
      </div>
      <div class="dwell-area">
        <div class="metric-row"><span>Hold to choose</span><strong id="dwell-text">0%</strong></div>
        <div class="progress"><div id="dwell-bar"></div></div>
        <p class="helper">Left/right moves through the choices and holding the centre selects the highlighted choice. Recalibrate if the camera or seating changes.</p>
      </div>
      <div class="camera-actions"><button class="secondary compact" onclick="startCal()">Recalibrate</button></div>
    </section>

    <section class="panel communication-panel">
      <div class="panel-title">
        <div><span class="number">02</span><h3>Available choices</h3></div>
        <span class="instruction">GAZE TO MOVE</span>
      </div>
      <div id="options" class="options"></div>
      <div class="spoken-box">
        <span>Last spoken / activated</span>
        <strong id="spoken">Ready when you are.</strong>
      </div>
    </section>

    <section class="panel support-panel">
      <div class="panel-title">
        <div><span class="number">03</span><h3>Room &amp; emergency</h3></div>
        <span class="instruction">ALWAYS AVAILABLE</span>
      </div>
      <p class="support-copy">Room light and fan are part of the gaze menu. An emergency help request is kept separate so it is easy to reach.</p>
      <div class="device-summary">
        <div><span>Room light</span><strong id="light-state">OFF</strong></div>
        <div><span>Fan</span><strong id="fan-state">OFF</strong></div>
      </div>
      <button class="sos" onclick="sendSOS()">I NEED HELP NOW</button>
    </section>
  </div>
</main>

<div id="cal-overlay" class="cal-overlay" hidden>
  <div class="cal-card">
    <div class="section-kicker">CALIBRATION</div>
    <h2 id="cal-title"></h2>
    <p id="cal-sub"></p>
    <div class="progress"><div id="cal-bar"></div></div>
    <button class="primary" id="cal-start" onclick="startCal()">Start calibration</button>
    <button class="secondary" id="cal-cancel" onclick="cancelCal()" hidden>Cancel</button>
  </div>
</div>

<script>
const $=id=>document.getElementById(id);
let renderedKey='',simMode=false;

function esc(v){return String(v).replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));}
function post(url,body){return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});}
function startCal(){return post('/api/calibrate/start');}
function cancelCal(){return post('/api/calibrate/cancel');}
function sim(d){return post('/api/sim',{direction:d});}

addEventListener('keydown',e=>{
  if(e.target&&/INPUT|TEXTAREA/.test(e.target.tagName))return;
  const k=e.key.toLowerCase();
  if(k==='c')startCal();
  else if(simMode){if(k==='a')sim('LEFT');else if(k==='s')sim('CENTER');else if(k==='d')sim('RIGHT');else if(k==='x')sim('NONE');}
});

function renderAlert(id,a){
  const el=$(id);
  if(!a){el.hidden=true;return;}
  el.hidden=false;
  el.className='alert '+(id==='patient-alert'?'patient-alert':'system-alert')+((a.level==='critical'||a.level==='danger')?' critical':'');
  el.innerHTML='<strong>'+esc(a.title)+'</strong><span>'+esc(a.message)+'</span>';
}

function renderCal(s){
  const c=s.calibration||{};
  let title='',sub='',pct=0,btn='';
  if(s.calibration_active){
    title='Look '+c.state;
    sub=c.prep>0?'Get ready... '+Math.ceil(c.prep):(s.face_detected?'Hold your gaze steady':'Face not detected - move into view');
    pct=(c.progress||0)*100;btn='cancel';
  }else if(c.state==='FAILED'){title='Calibration failed';sub=c.message||'';btn='start';}
  else if(!s.calibrated){title='Calibration needed';sub='Press Start (or the C key) and follow the prompts.';btn='start';}
  else{$('cal-overlay').hidden=true;return;}
  $('cal-overlay').hidden=false;
  $('cal-title').textContent=title;$('cal-sub').textContent=sub;$('cal-bar').style.width=pct+'%';
  $('cal-start').hidden=btn!=='start';$('cal-cancel').hidden=btn!=='cancel';
}

function renderOptions(active,options){
  $('options').innerHTML=options.map((item,i)=>{
    const cur=i===active;
    return '<div class="option '+(cur?'active':'')+'">'+
      '<div class="option-category">'+esc(item.category||'Communication')+'</div>'+
      '<strong>'+esc(item.label)+'</strong>'+
      '<small>'+esc(item.phrase||'')+'</small>'+
      (cur?'<span class="target">CURRENT</span>':'')+'</div>';
  }).join('');
}

function render(s){
  simMode=!!s.sim;
  const opts=s.options||[],pct=Math.round((s.dwell||0)*100),d=s.devices||{};
  const face=!!s.face_detected,centered=!!s.face_centered,good=!!s.tracking_quality;
  $('kicker').textContent='PATIENT - '+String(s.patient_name||'').toUpperCase();
  $('direction').textContent=s.calibration_active?'CALIBRATING':(!s.calibrated?'SETUP NEEDED':(face?s.gaze:'NO FACE'));
  $('option-count').textContent=opts.length+' choices';
  $('dwell-bar').style.width=pct+'%';$('dwell-text').textContent=pct+'%';
  $('spoken').textContent=s.last_message||'Ready when you are.';
  $('light-state').textContent=d.light==='on'?'ON':'OFF';
  $('fan-state').textContent=d.fan==='on'?'ON':'OFF';
  $('face-state').textContent=face?'Ready':'Not detected';
  $('head-state').textContent=face?(centered?'Good position':'Move closer / centre'):'Waiting';
  $('tracking-state').textContent=good?'Good':'Adjust gaze / keep eyes open';
  $('face-state').className=face?'good':'warn';
  $('head-state').className=face&&centered?'good':'warn';
  $('tracking-state').className=good?'good':'warn';
  $('system-status').textContent=s.calibration_active?'Calibrating':(s.calibration_required?'Setup required':(s.camera_ok?'Ready':'Camera check'));
  $('status-dot').classList.toggle('bad',!s.camera_ok);
  renderAlert('patient-alert',s.patient_alert);
  renderAlert('system-alert',s.system_alert);
  const hint=$('sim-hint');hint.hidden=!s.sim;
  if(s.sim)hint.textContent='Simulation: A = look left, S = centre, D = look right, X = no face, C = calibrate. Now: '+s.sim_direction;
  renderCal(s);
  const key=s.index+'|'+opts.length;
  if(key!==renderedKey){renderedKey=key;renderOptions(s.index,opts);}
}

async function refresh(){
  try{render(await (await fetch('/api/state')).json());}
  catch(e){$('system-status').textContent='Connection unavailable';$('status-dot').classList.add('bad');}
}

async function sendSOS(){
  try{await post('/api/sos');refresh();}
  catch(e){renderAlert('system-alert',{level:'warning',title:'Help request could not be recorded',message:'Please ask your caregiver for assistance.'});}
}

const cam=$('patient-camera');
cam.addEventListener('load',()=>{$('camera-feed-error').hidden=true;});
cam.addEventListener('error',()=>{
  $('camera-feed-error').hidden=false;
  if(!simMode)setTimeout(()=>{cam.src='/video_feed?retry='+Date.now();},3000);
});

setInterval(refresh,150);
refresh();
</script>
</body>
</html>"""

LOGIN_TMPL = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ET AAC - Caregiver sign in</title>
<style>
:root{--ink:#1f2933;--muted:#687585;--line:#dce2e8;--paper:#fff;--page:#f4f6f7;--accent:#275d8f;--danger:#a52d2d;--danger-soft:#fff1f1}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font-family:"Segoe UI",Arial,sans-serif;min-height:100vh;display:grid;place-items:center;padding:20px}
form{width:min(360px,100%);background:var(--paper);border:1px solid var(--line);padding:26px;display:flex;flex-direction:column;gap:12px}
.eyebrow{font-size:10px;font-weight:800;letter-spacing:1.7px;color:var(--muted)}h1{margin:0 0 6px;font-size:22px;font-weight:650}
label{font-size:11px;color:var(--muted)}input{padding:11px;font:inherit;border:1px solid var(--line)}
button{padding:11px;font:inherit;font-weight:650;border:1px solid var(--accent);background:var(--accent);color:#fff;cursor:pointer}
.err{padding:9px 12px;border-left:4px solid var(--danger);background:var(--danger-soft);color:#762020;font-size:12px}.err:empty{display:none}
</style></head><body>
<form method="post" action="/login">
<div><div class="eyebrow">ET AAC</div><h1>Caregiver sign in</h1></div>
<div class="err">__ERR__</div>
<label>Username<input name="username" autofocus autocomplete="username"></label>
<label>Password<input name="password" type="password" autocomplete="current-password"></label>
<button>Sign in</button>
</form></body></html>"""

CAREGIVER_TMPL = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ET AAC - Caregiver</title>
  <style>__CSS__</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <div class="brand-mark">AAC</div>
    <div><div class="eyebrow">ET AAC</div><h1>Caregiver console</h1></div>
  </div>
  <div class="system-state"><span id="status-dot"></span><span id="connection">Connecting</span>
    <span class="who">__USER__<a href="/logout">Sign out</a></span></div>
</header>

<main class="page">
  <section class="intro">
    <div>
      <div class="section-kicker" id="kicker">PATIENT</div>
      <h2>Support at a glance</h2>
      <p>Communication, alerts, setup and room controls in one place.</p>
    </div>
    <div class="patient-chip"><span>Patient</span><strong id="chip-name">-</strong></div>
  </section>

  <section id="critical-alert" class="alert critical" hidden></section>
  <section id="patient-warning" class="alert patient-warning" hidden></section>
  <section id="system-warning" class="alert system-warning" hidden></section>

  <div class="caregiver-grid">
    <section class="panel live-feed-panel">
      <div class="panel-title">
        <div><span class="number">01</span><h3>Patient live view</h3></div>
        <span class="instruction">LIVE</span>
      </div>
      <div class="caregiver-camera">
        <img id="caregiver-camera" src="/video_feed" alt="Live patient camera feed">
        <div id="caregiver-camera-error" class="camera-feed-error" hidden>Live video is shown only on the patient's own computer. Remote video stays disabled until an authenticated stream exists.</div>
      </div>
      <div class="camera-note">
        <span id="camera">Checking camera</span>
        <span>Remote video is off by design.</span>
      </div>
    </section>

    <section class="panel communication-status-panel">
      <div class="panel-title">
        <div><span class="number">02</span><h3>Communication</h3></div>
        <span class="instruction">PATIENT</span>
      </div>
      <div class="large-message" id="message">Waiting for patient...</div>
      <div class="summary-grid">
        <div><span>Current selection</span><strong id="selection">-</strong></div>
        <div><span>Gaze</span><strong id="direction">-</strong></div>
        <div><span>Last update</span><strong id="updated">-</strong></div>
      </div>
    </section>

    <section class="panel patient-status-panel">
      <div class="panel-title"><div><span class="number">03</span><h3>Patient status</h3></div></div>
      <div class="check-row"><span>Face detection</span><strong id="face">Checking</strong></div>
      <div class="check-row"><span>Patient position</span><strong id="position">Checking</strong></div>
      <div class="check-row"><span>Eye tracking</span><strong id="tracking">Checking</strong></div>
      <div class="check-row"><span>Gaze calibration</span><strong id="calibration">Checking</strong></div>
      <div class="check-row"><span>Voice output</span><strong id="voice-status">Checking</strong></div>
      <div class="check-row"><span>Hardware</span><strong id="hardware">-</strong></div>
    </section>

    <section class="panel notifications-panel">
      <div class="panel-title">
        <div><span class="number">04</span><h3>Notifications</h3><span id="notification-count" class="badge">0</span></div>
        <div class="panel-actions">
          <button class="secondary compact" onclick="markNotificationsRead()">Mark read</button>
          <button class="secondary compact" id="browser-alerts" onclick="enableBrowserAlerts()">Enable browser alerts</button>
        </div>
      </div>
      <div id="notifications" class="events notification-list"><div class="empty">No priority notifications.</div></div>
    </section>

    <section class="panel">
      <div class="panel-title">
        <div><span class="number">05</span><h3>Patient setup</h3></div>
        <span class="instruction">CAREGIVER</span>
      </div>
      <p class="muted">Run calibration whenever the camera position or patient seating changes. It runs on the patient's screen.</p>
      <div class="setup-actions">
        <button class="primary" id="start" onclick="startCalibration()">Start calibration</button>
        <button class="secondary" id="cancel" onclick="cancelCalibration()" disabled>Cancel</button>
      </div>
      <div class="calibration-progress"><span id="cal-step">Ready</span><strong id="cal-count">0 / 25</strong></div>
    </section>

    <section class="panel">
      <div class="panel-title">
        <div><span class="number">06</span><h3>Room controls</h3></div>
        <span class="instruction">REMOTE</span>
      </div>
      <div class="device-grid">
        <button class="device" onclick="toggleDevice('light')"><span>Room light</span><strong id="lights">OFF</strong></button>
        <button class="device" onclick="toggleDevice('fan')"><span>Fan</span><strong id="fan">OFF</strong></button>
      </div>
      <div class="ambient"><span>Ambient light</span><strong id="ambient">-</strong></div>
    </section>

    <section class="panel">
      <div class="panel-title">
        <div><span class="number">07</span><h3>Voice &amp; SOS</h3></div>
        <span class="instruction">PATIENT TERMINAL</span>
      </div>
      <div class="check-row"><span>Last spoken phrase</span><strong id="voice-last">-</strong></div>
      <button class="primary" onclick="testVoice()">Test voice output</button>
      <button class="secondary full-width" onclick="acknowledgeSOS()">Acknowledge latest SOS</button>
      <p id="voice-result" class="muted"></p>
    </section>

    <section class="panel history">
      <div class="panel-title">
        <div><span class="number">08</span><h3>Patient activity</h3></div>
        <div class="panel-actions">
          <button class="secondary compact" onclick="openActivityLog()">View full log</button>
        </div>
      </div>
      <p class="muted">Patient requests, smart-home actions, SOS events, warnings, setup events and the result of every command you send are recorded here.</p>
      <div id="events" class="events"><div class="empty">Waiting for activity.</div></div>
    </section>
  </div>

  <div id="activity-modal" class="modal" hidden>
    <div class="modal-card">
      <div class="modal-head">
        <div><div class="section-kicker">PATIENT RECORD</div><h3>Activity log</h3></div>
        <button class="close" onclick="closeActivityLog()">Close</button>
      </div>
      <p class="muted">Latest activity records for this patient.</p>
      <div id="activity-list" class="events log-list"></div>
    </div>
  </div>
</main>

<script>
const $=id=>document.getElementById(id);
const text=(id,v)=>{$(id).textContent=v;};
const fmt=v=>v?new Date(v).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}):'-';
const esc=v=>String(v).replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
let events=[],localEvents=[],firstSync=true,known=new Set(),sosPending=false,lastRead=0;
try{lastRead=Number(localStorage.getItem('et_notification_read')||0);}catch(e){}

async function api(path,opt){
  const r=await fetch(path,opt);
  if(r.status===401){location='/login';throw new Error('auth');}
  if(!r.ok)throw new Error('HTTP '+r.status);
  return r.json();
}

function alertBox(id,a){
  const e=$(id);
  if(!a){e.hidden=true;return;}
  e.hidden=false;
  e.innerHTML='<strong>'+esc(a.title)+'</strong><span>'+esc(a.message)+'</span>';
}

function renderStatus(s){
  const d=s.devices||{},v=s.voice||{},counts=s.calibration_counts||{};
  const active=!!s.calibration_active,step=s.calibration_step||'';
  sosPending=!!s.sos_pending;
  text('connection','Patient system online');
  $('status-dot').classList.toggle('bad',!s.camera_ok);
  text('kicker','PATIENT - '+String(s.patient_id||'').toUpperCase());
  text('chip-name',s.patient_name||'-');
  text('message',s.last_message||'No communication yet');
  text('selection',s.active_option||'-');
  text('direction',String(s.gaze||'-').toUpperCase());
  text('updated',fmt((s.ts||0)*1000));
  text('camera',s.camera_ok?'Camera ready':'Camera unavailable');
  text('face',s.face_detected?'Detected':'Not detected');
  text('position',s.face_centered?'Good':'Reposition patient');
  text('tracking',s.tracking_quality?'Good':'Adjust patient gaze');
  text('calibration',active?'In progress':(s.calibrated?'Ready':'Required'));
  text('hardware',s.hardware_mode||'simulation');
  text('lights',d.light==='on'?'ON':'OFF');
  text('fan',d.fan==='on'?'ON':'OFF');
  text('ambient',d.ldr==null?'-':Math.round(d.ldr/4095*100)+'%');   // assumes a 12-bit ESP32 ADC reading
  text('voice-status',v.available?'Ready':'Unavailable');
  text('voice-last',v.last_text||'-');
  text('cal-step',active?step:'Ready');
  text('cal-count',active?((counts[step]||0)+' / 25'):'0 / 25');
  $('start').disabled=active;$('cancel').disabled=!active;
  const pa=s.patient_alert,crit=pa&&(pa.level==='critical'||pa.level==='danger');
  alertBox('critical-alert',crit?pa:null);
  alertBox('patient-warning',pa&&!crit?pa:null);
  alertBox('system-warning',s.system_alert||null);
}

const norm=e=>({id:e.ts+'-'+e.type+'-'+e.text,type:e.type,message:e.text,level:e.level||'info',createdAt:Math.round(e.ts*1000)});
const isPriority=e=>['warning','danger','critical'].includes(String(e.level||'info'));
const allEvents=()=>localEvents.concat(events).sort((a,b)=>b.createdAt-a.createdAt);

function eventElement(e){
  const row=document.createElement('div');
  row.className='event '+esc(e.level||'info');
  const act=(e.type==='sos'&&sosPending)?'<button class="event-action">Acknowledge</button>':'';
  row.innerHTML='<span>'+esc(e.message||'')+'</span><time>'+fmt(e.createdAt)+'</time>'+act;
  const b=row.querySelector('button');if(b)b.addEventListener('click',acknowledgeSOS);
  return row;
}
function renderActivity(){
  const el=$('events'),list=allEvents();el.innerHTML='';
  if(!list.length){el.innerHTML='<div class="empty">No activity recorded.</div>';return;}
  list.slice(0,12).forEach(e=>el.appendChild(eventElement(e)));
}
function renderNotifications(){
  const important=events.filter(isPriority).slice(0,10);
  text('notification-count',String(important.filter(e=>e.createdAt>lastRead).length));
  const el=$('notifications');el.innerHTML='';
  if(!important.length){el.innerHTML='<div class="empty">No priority notifications.</div>';return;}
  important.forEach(e=>el.appendChild(eventElement(e)));
}
function handleEvents(list){
  events=list;
  if(firstSync){
    list.forEach(e=>known.add(e.id));
    firstSync=false;
  }else{
    list.filter(isPriority).forEach(e=>{if(!known.has(e.id)){known.add(e.id);maybeBrowserNotify(e);}});
  }
  renderActivity();renderNotifications();
}
function addLocal(message,level){
  localEvents.unshift({id:'local-'+Date.now(),type:'local',message,level:level||'info',createdAt:Date.now()});
  localEvents=localEvents.slice(0,20);renderActivity();
}

async function send(type,payload,label){
  try{
    const c=await api('/api/caregiver/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type,payload:payload||{}})});
    addLocal(label+' sent ('+c.id+') - waiting for the patient system to confirm');
  }catch(e){addLocal(label+' could not be sent','warning');}
  load();
}
const startCalibration=()=>send('calibrate',{},'Calibration request');
const cancelCalibration=()=>send('cancel_calibration',{},'Calibration cancel');
const acknowledgeSOS=()=>send('sos_acknowledge',{},'SOS acknowledgement');
function toggleDevice(dev){
  const on=$(dev==='light'?'lights':'fan').textContent==='ON';
  send(dev+(on?'_off':'_on'),{},'Room '+dev+' '+(on?'OFF':'ON'));
}
function testVoice(){
  text('voice-result','Test phrase sent - the result appears in the activity list.');
  send('speak',{text:'Voice output is working.'},'Voice test');
}

function markNotificationsRead(){
  const newest=events.filter(isPriority).reduce((m,e)=>Math.max(m,e.createdAt),0);
  if(newest)lastRead=newest;
  try{localStorage.setItem('et_notification_read',String(lastRead));}catch(e){}
  renderNotifications();
}
async function enableBrowserAlerts(){
  if(!('Notification' in window)){addLocal('Browser alerts are not supported','warning');return;}
  const p=await Notification.requestPermission();
  text('browser-alerts',p==='granted'?'Browser alerts enabled':'Browser alerts unavailable');
}
function maybeBrowserNotify(e){
  if(!('Notification' in window)||Notification.permission!=='granted'||document.visibilityState==='visible')return;
  new Notification('ET AAC - Patient alert',{body:String(e.message||'Patient activity needs attention.')});
}
function openActivityLog(){
  const el=$('activity-list');el.innerHTML='';
  const list=allEvents();
  if(!list.length)el.innerHTML='<div class="empty">No activity recorded.</div>';
  else list.forEach(e=>el.appendChild(eventElement(e)));
  $('activity-modal').hidden=false;
}
function closeActivityLog(){$('activity-modal').hidden=true;}

async function load(){
  try{
    renderStatus(await api('/api/caregiver/status'));
    handleEvents((await api('/api/caregiver/events?limit=100')).map(norm));
  }catch(e){
    if(e.message!=='auth'){text('connection','Patient system unavailable');$('status-dot').classList.add('bad');}
  }
}

$('caregiver-camera').addEventListener('error',()=>{$('caregiver-camera-error').hidden=false;});
setInterval(load,1000);
load();
</script>
</body>
</html>"""

PATIENT_HTML = PATIENT_TMPL.replace("__CSS__", PATIENT_CSS + PATIENT_EXTRA_CSS)
LOGIN_HTML = LOGIN_TMPL
CAREGIVER_HTML = CAREGIVER_TMPL.replace("__CSS__", CAREGIVER_CSS + CAREGIVER_EXTRA_CSS)


# --------------------------------------------------------------------------- Flask app
def create_app(rt):
    ensure_data_dir()
    app = Flask(__name__)
    if SECRET_FILE.exists():
        app.secret_key = SECRET_FILE.read_text().strip()
    else:
        key = secrets.token_hex(32)
        SECRET_FILE.write_text(key)
        try:
            os.chmod(SECRET_FILE, 0o600)
        except OSError:
            pass
        app.secret_key = key
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)
    failures = collections.defaultdict(list)

    def local_only():
        if request.remote_addr not in ("127.0.0.1", "::1"):
            abort(403)

    def current_user():
        return session.get("user")

    def caregiver_required():
        user = current_user()
        if not user:
            abort(401)
        users = load_json(USERS_FILE, {}) or {}
        if rt.pid not in users.get(user, {}).get("patients", []):   # ownership (FR-10)
            abort(403)
        return user

    # ---- patient side
    @app.route("/")
    def patient_page():
        local_only()
        return Response(PATIENT_HTML, mimetype="text/html")

    @app.route("/api/connect")
    def connect():
        return jsonify({"patient_id": rt.pid, "device_id": rt.cfg["device_id"],
                        "calibrated": rt.calib.ready, "mode": "simulation" if rt.sim else "camera"})

    @app.route("/api/state")
    def state():
        local_only()
        return jsonify(rt.patient_view())

    @app.route("/api/sim", methods=["POST"])
    def sim():
        local_only()
        if not rt.sim:
            abort(404)
        d = (request.get_json(silent=True) or {}).get("direction")
        if d in ("LEFT", "CENTER", "RIGHT", "NONE"):
            rt.sim_direction = d
        return jsonify({"direction": rt.sim_direction})

    @app.route("/api/calibrate/start", methods=["POST"])
    def cal_start():
        local_only()
        return jsonify({"ok": rt.start_calibration()[0]})

    @app.route("/api/calibrate/cancel", methods=["POST"])
    def cal_cancel():
        local_only()
        ok, msg = rt.cancel_calibration()
        return jsonify({"ok": ok, "message": msg})

    @app.route("/api/sos", methods=["POST"])
    def sos():
        local_only()
        rt.speaker.say("I need help now. Please come.")
        rt.raise_sos("patient screen button")
        return jsonify({"ok": True,
                        "message": "Your help request has been recorded for the caregiver."})

    @app.route("/video_feed")
    def video_feed():
        local_only()     # remote live video is out of scope (PRD)

        def gen():
            while True:
                with rt.frame_lock:
                    jpg = rt.frame_jpeg
                if jpg:
                    yield b"--f\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
                time.sleep(0.06)
        if rt.sim or cv2 is None:
            abort(404)
        return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=f")

    # ---- caregiver side
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return Response(LOGIN_HTML.replace("__ERR__", ""), mimetype="text/html")
        ip = request.remote_addr
        now = time.time()
        failures[ip] = [t for t in failures[ip] if now - t < 300]
        if len(failures[ip]) >= 5:
            return Response(LOGIN_HTML.replace("__ERR__", "Too many attempts. Wait 5 minutes."),
                            status=429, mimetype="text/html")
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        rec = (load_json(USERS_FILE, {}) or {}).get(user)
        if rec and account_role(rec) == "caregiver":
            _, h = hash_password(pw, rec["salt"])
            if secrets.compare_digest(h, rec["hash"]):
                session.clear()
                session["user"] = user
                rt.log_event("auth", "Caregiver signed in: %s" % user)
                return redirect("/caregiver")
        failures[ip].append(now)
        return Response(LOGIN_HTML.replace("__ERR__", "Invalid username or password"),
                        status=401, mimetype="text/html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.route("/caregiver")
    def caregiver_page():
        if not current_user():
            return redirect("/login")
        user = caregiver_required()
        return Response(CAREGIVER_HTML.replace("__USER__", html.escape(user)), mimetype="text/html")

    @app.route("/api/caregiver/status")
    def cg_status():
        caregiver_required()
        return jsonify(rt.status())

    @app.route("/api/caregiver/events")
    def cg_events():
        caregiver_required()
        try:
            limit = max(1, min(int(request.args.get("limit", 50)), 200))
        except ValueError:
            limit = 50
        return jsonify(list(rt.events)[:limit])

    @app.route("/api/caregiver/commands")
    def cg_commands():
        caregiver_required()
        return jsonify(rt.commands.list()[:20])

    @app.route("/api/caregiver/command", methods=["POST"])
    def cg_command():
        user = caregiver_required()
        if not request.is_json:             # blocks simple cross-site form posts
            abort(415)
        body = request.get_json(silent=True) or {}
        try:
            cmd = rt.commands.submit(body.get("type"), body.get("payload"), by=user)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        rt.log_event("command", "%s requested by %s" % (cmd["type"], user), {"id": cmd["id"]})
        return jsonify(cmd)

    @app.errorhandler(401)
    def e401(_):
        return jsonify({"error": "authentication required"}), 401

    @app.errorhandler(403)
    def e403(_):
        return jsonify({"error": "forbidden"}), 403

    return app


# --------------------------------------------------------------------------- users CLI
def add_caregiver(username, patient_id):
    ensure_data_dir()
    pw = getpass.getpass("Password for %s: " % username)
    if len(pw) < 8:
        sys.exit("Use at least 8 characters.")
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    users = load_json(USERS_FILE, {}) or {}
    salt, h = hash_password(pw)
    patients = set(users.get(username, {}).get("patients", [])) | {patient_id}
    users[username] = {"salt": salt, "hash": h, "role": "caregiver", "patients": sorted(patients)}
    save_json(USERS_FILE, users)
    print("Caregiver '%s' saved with access to patient '%s'." % (username, patient_id))


def add_user(username, role, patient_id):
    ensure_data_dir()
    pw = getpass.getpass("Password for %s: " % username)
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    ok, msg = create_account(username, pw, role, patient_id)
    print(msg if ok else "Not created: " + msg)


def ensure_default_caregiver(pid):
    users = load_json(USERS_FILE, None)
    if users:
        return
    pw = secrets.token_urlsafe(9)
    salt, h = hash_password(pw)
    save_json(USERS_FILE, {"caregiver": {"salt": salt, "hash": h, "role": "caregiver", "patients": [pid]}})
    print("=" * 62)
    print(" First run: caregiver login created (shown only once)")
    print("   username: caregiver     password: %s" % pw)
    print(" Create your own with:  python aac_system.py --add-caregiver NAME")
    print("=" * 62)


# --------------------------------------------------------------------------- self-test
def selftest():
    import tempfile
    global DATA_DIR, CONFIG_FILE, CALIB_FILE, USERS_FILE, EVENTS_FILE, SECRET_FILE, SCREEN_CALIB_FILE
    tmp = Path(tempfile.mkdtemp())
    DATA_DIR = tmp
    CONFIG_FILE, CALIB_FILE = tmp / "patient_config.json", tmp / "gaze_calibration.json"
    SCREEN_CALIB_FILE = tmp / "screen_calibration.json"
    USERS_FILE, EVENTS_FILE, SECRET_FILE = tmp / "users.json", tmp / "events.jsonl", tmp / "secret_key"
    ok = 0

    def check(cond, name):
        nonlocal ok
        print(("PASS  " if cond else "FAIL  ") + name)
        if not cond:
            sys.exit(1)
        ok += 1

    # calibration state machine + validation
    cal = Calibrator()
    t = 100.0
    cal.start(t)
    t += CALIB_PREP_SECONDS + 0.1
    for d, base in (("LEFT", 0.35), ("CENTER", 0.5), ("RIGHT", 0.65)):
        check(cal.state == d, "calibrator in %s phase" % d)
        prof = None
        for _ in range(CALIB_SAMPLES):
            prof = cal.feed(base + random.uniform(-0.01, 0.01), t)
        t += CALIB_PREP_SECONDS + 0.1
    check(cal.state == "COMPLETE" and prof is not None, "calibration completes after 3x25 samples")
    bad = {"LEFT": [0.5] * 25, "CENTER": [0.5] * 25, "RIGHT": [0.5] * 25}
    check(not Calibrator.validate(bad)[0], "validation rejects overlapping directions")

    # webcam that mirrors the picture: values fall from left to right
    rev = {"LEFT": [0.56] * 25, "CENTER": [0.46] * 25, "RIGHT": [0.25] * 25}
    ok_rev, _, prof_rev = Calibrator.validate(rev)
    check(ok_rev and prof_rev["invert"], "reversed (mirrored) readings are accepted")
    c_rev = Calibration("p-rev")
    c_rev.set(prof_rev)
    check([c_rev.classify(v) for v in (0.58, 0.46, 0.25)] == ["LEFT", "CENTER", "RIGHT"],
          "classifier handles inverted profile")

    # classification + persistence + patient reset
    c = Calibration("p1")
    c.set(prof)
    check([c.classify(v) for v in (0.30, 0.50, 0.70)] == ["LEFT", "CENTER", "RIGHT"], "classifier L/C/R")
    check(Calibration("p1").ready, "profile persists")
    check(not Calibration("p2").ready, "changing patient resets profile")

    # dwell + navigation (double-dwell: need 2 consecutive dwells to select)
    picked = []
    eng = AACEngine(AAC_OPTIONS, picked.append)
    eng.update("RIGHT", 0.0)
    check(eng.index == 1, "RIGHT moves forward")
    eng.update("RIGHT", 0.5)
    check(eng.index == 1, "no repeat before %.1fs" % NAV_REPEAT_SECONDS)
    eng.update("RIGHT", 1.2)
    check(eng.index == 2, "repeat after hold")
    eng.update("LEFT", 1.3)
    check(eng.index == 1, "LEFT moves back")
    # First dwell: CENTER for 2s -> does NOT select yet (only 1 of 2 dwells)
    eng.update("CENTER", 2.0)
    eng.update("CENTER", 3.9)
    check(not picked, "no selection before first 2 s dwell completes")
    eng.update("CENTER", 4.05)
    check(not picked, "first dwell completes but no selection yet (double-dwell)")
    check(eng.dwell_count == 1, "dwell_count is 1 after first dwell")
    # Must look away to re-arm, then dwell again
    eng.update("NONE", 4.1)    # look away: re-arms
    eng.update("CENTER", 5.0)  # start second dwell
    eng.update("CENTER", 6.9)
    check(not picked, "no selection before second 2 s dwell completes")
    eng.update("CENTER", 7.05)
    check(len(picked) == 1, "selection after double-dwell (2x CENTER)")
    # No re-select without looking away first
    eng.update("CENTER", 10.0)
    eng.update("CENTER", 13.0)
    check(len(picked) == 1, "no re-select without looking away")
    # Re-arm by looking LEFT then do another double-dwell
    eng.update("LEFT", 13.1)
    eng.update("CENTER", 13.5)
    eng.update("CENTER", 15.55)   # first dwell done
    eng.update("NONE", 15.6)     # look away to re-arm
    eng.update("CENTER", 16.0)
    eng.update("CENTER", 18.05)  # second dwell done
    check(len(picked) == 2, "re-armed after looking away, double-dwell selects again")
    # Losing face in the middle resets dwell
    eng.update("CENTER", 20.0)
    eng.update("NONE", 21.0)
    eng.update("CENTER", 21.5)
    check(eng.dwell_progress(21.6) < 0.3, "losing the face resets dwell progress")

    check(c.classify(0.43) == "CENTER" and c.classify(0.43, "LEFT") == "LEFT",
          "hysteresis keeps the current zone near a boundary")

    # screen pointer: synthetic eyes -> fit -> predict
    if np is not None:
        import math
        rng = random.Random(1)

        def synth(x, y):
            return (0.5 + 0.35 * (x - 0.5) + rng.uniform(-.01, .01), 0.06 * (y - 0.5) + rng.uniform(-.004, .004),
                    0.12 * (x - 0.5) + rng.uniform(-.005, .005), 0.10 * (y - 0.5) + rng.uniform(-.005, .005))
        sc = ScreenCalibrator()
        t = 200.0
        sc.start(t)
        model = None
        for px, py in SCREEN_POINTS:
            t += SCREEN_PREP_SECONDS + 0.1
            for _ in range(SCREEN_SAMPLES):
                model = sc.feed(synth(px, py), t) or model
                t += 0.03
        check(sc.state == "COMPLETE" and model is not None, "pointer calibration completes after 9 dots")
        mp_ = ScreenMapper("p-scr")
        mp_.set(model)
        worst = max(math.hypot(mp_.predict(synth(px, py))[0] - px, mp_.predict(synth(px, py))[1] - py)
                    for px, py in SCREEN_POINTS)
        check(worst < 0.06, "pointer lands within 6%% of the target (worst %.3f)" % worst)
        check(ScreenMapper("p-scr").ready and not ScreenMapper("other").ready, "pointer profile persists per patient")
        rt_s = Runtime(sim=True, tts=False)
        rt_s.start_screen_calibration()
        rt_s.step(0.5, True, now=1.0, feats=(0.5, 0, 0, 0))
        check(rt_s.gaze == "NONE" and rt_s.pointer is None, "menu is frozen while pointer calibration runs")
        rt_s.cancel_calibration()
        check(not rt_s.screen_cal.active, "pointer calibration can be cancelled")
        flat = [((0.5, 0.5), (0.5, 0, 0, 0))] * 40
        check(not fit_screen_model(flat)[0], "degenerate pointer data is rejected")

    # direction debounce (needs STABLE_FRAMES identical frames to switch)
    rt0 = Runtime(sim=True, tts=False)
    rt0.gaze = "CENTER"
    check(rt0._stable_gaze("LEFT") == "CENTER", "single noisy frame does not change direction")
    check(rt0._stable_gaze("LEFT") == "LEFT", "direction accepted after %d frames" % STABLE_FRAMES)
    check(rt0._stable_gaze("NONE") == "NONE", "lost tracking clears direction immediately")
    if cv2 is not None:
        dark = np.full((48, 64, 3), 20, np.uint8)
        dark[10:30, 10:30] = 40
        out = LowLightEnhancer().apply(dark)
        check(out.shape == dark.shape and out.std() >= dark.std(), "CLAHE keeps shape and boosts contrast")

    # command lifecycle
    states = []
    store = CommandStore(lambda c: (c["type"] != "fail", "ran"), lambda c: states.append(c["state"]))
    a = store.submit("light_on")
    store.process_one(a["id"])
    check(states == ["processing", "completed"], "command pending->processing->completed")
    b = store.submit("calibrate")
    store.handler = lambda c: (False, "boom")
    store.process_one(b["id"])
    check(store.items[b["id"]]["state"] == "failed", "failed command reported as failed")
    try:
        store.submit("rm -rf")
        check(False, "unknown command rejected")
    except ValueError:
        check(True, "unknown command rejected")

    # hardware (simulated) + full runtime in simulation
    rt = Runtime(sim=True, tts=False)
    check(rt.hw.set("light", True)[0] and rt.hw.state["light"] == "on", "simulated light relay")
    rt.start_calibration()
    for d in ("LEFT", "CENTER", "RIGHT"):
        base = {"LEFT": 0.35, "CENTER": 0.5, "RIGHT": 0.65}[d]
        ps = rt.calibrator.phase_start
        for i in range(SMOOTH_WINDOW + 1):                  # warm the smoothing buffer during prep
            rt.step(base, True, now=ps + 0.1 + i * 0.01)
        for i in range(CALIB_SAMPLES):
            rt.step(base, True, now=ps + CALIB_PREP_SECONDS + 0.1 + i * 0.05)
    check(rt.calib.ready, "runtime completes calibration end-to-end")
    check(rt.status()["calibrated"], "status reports calibrated")
    json.dumps(rt.status())
    json.dumps(rt.patient_view())
    check(len(rt.patient_view()["options"]) == 21, "21 choices fill the 3 x 7 grid, JSON-safe views")
    rt.raise_sos("test")
    check(rt.status()["patient_alert"]["level"] == "critical", "SOS raises a critical alert")
    done, _ = rt.execute_command({"type": "sos_acknowledge", "by": "tester", "payload": {}})
    check(done and not rt.sos_pending, "caregiver can acknowledge SOS")

    # web layer
    app = create_app(rt)
    cl = app.test_client()
    check(b"Patient communication" in cl.get("/").data, "patient page served")
    check(cl.get("/api/state").get_json()["calibrated"], "patient state API")
    check(cl.get("/api/caregiver/status").status_code == 401, "caregiver API needs login")
    salt, h = hash_password("testpass123")
    save_json(USERS_FILE, {"tester": {"salt": salt, "hash": h, "patients": [rt.pid]},
                           "other": {"salt": salt, "hash": h, "patients": ["someone-else"]}})
    check(cl.post("/login", data={"username": "tester", "password": "nope"}).status_code == 401,
          "wrong password rejected")
    check(cl.post("/login", data={"username": "tester", "password": "testpass123"}).status_code == 302,
          "caregiver login works")
    check(b"Caregiver console" in cl.get("/caregiver").data, "caregiver page served")
    r = cl.post("/api/caregiver/command", json={"type": "light_on"})
    cid = r.get_json()["id"]
    check(r.status_code == 200 and r.get_json()["state"] == "pending", "command accepted as pending")
    rt.commands.process_one(cid)
    check(rt.commands.items[cid]["state"] == "completed" and rt.hw.state["light"] == "on",
          "command executed on the patient side")
    cl2 = app.test_client()
    cl2.post("/login", data={"username": "other", "password": "testpass123"})
    check(cl2.get("/api/caregiver/status").status_code == 403, "caregiver of another patient is refused")
    # role-based desktop login + live caregiver message
    check(create_account("pat_user", "patientpass1", "patient")[0], "patient account created")
    check(create_account("care_user", "caregiverpass1", "caregiver", rt.pid)[0], "caregiver account created")
    check(not create_account("pat_user", "patientpass1", "patient")[0], "duplicate username refused")
    check(authenticate("pat_user", "patientpass1", "patient")[0], "patient logs in through the patient box")
    check(not authenticate("pat_user", "patientpass1", "caregiver")[0], "patient cannot use the caregiver box")
    check(not authenticate("care_user", "wrongpass123", "caregiver")[0], "wrong caregiver password refused")
    check(authenticate("care_user", "caregiverpass1", "caregiver")[0], "caregiver logs in through the caregiver box")
    check(cl.post("/login", data={"username": "pat_user", "password": "patientpass1"}).status_code == 401,
          "patient account cannot open the web caregiver page")
    water = next(o for o in AAC_OPTIONS if o["label"] == "Water")
    rt.on_select(water)
    check(rt.status()["patient_request"] == "Patient wants water", "caregiver sees 'Patient wants water' live")
    print("\nAll %d checks passed." % ok)


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="AI-powered AAC with eye tracking (software side)")
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to allow caregivers on the LAN")
    ap.add_argument("--port", type=int, default=int(os.environ.get("ET_PORT", 5000)))
    ap.add_argument("--camera", type=int, default=int(os.environ.get("ET_CAMERA", 0)))
    ap.add_argument("--sim", action="store_true", help="simulate gaze with the keyboard (no camera)")
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--no-enhance", action="store_true", help="turn off CLAHE low-light enhancement")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list-cameras", action="store_true", help="show which camera indexes work")
    ap.add_argument("--test-camera", action="store_true",
                    help="open a window showing what the face tracker sees")
    ap.add_argument("--add-caregiver", metavar="USERNAME")
    ap.add_argument("--add-user", metavar="USERNAME", help="create a login (use with --role)")
    ap.add_argument("--role", choices=ROLES, default="caregiver", help="role for --add-user")
    ap.add_argument("--patient", help="patient id for --add-caregiver (default: current patient)")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    if args.selftest:
        return selftest()
    if args.list_cameras:
        return list_cameras()
    if args.test_camera:
        return test_camera(args.camera)
    ensure_data_dir()
    cfg = load_patient_config()
    if args.add_user:
        return add_user(args.add_user, args.role, args.patient or cfg["patient_id"])
    if args.add_caregiver:
        return add_caregiver(args.add_caregiver, args.patient or cfg["patient_id"])

    rt = Runtime(sim=args.sim, tts=not args.no_tts)
    ensure_default_caregiver(rt.pid)
    rt.speaker.start()
    rt.commands.start()
    rt.hw.start_polling()
    rt.fb.start()
    VisionWorker(rt, args.camera, enhance=not args.no_enhance).start()
    rt.log_event("system", "AAC system started (%s)" % ("simulation" if args.sim else "camera"))

    app = create_app(rt)
    print("\nPatient terminal : http://127.0.0.1:%d/" % args.port)
    print("Caregiver        : http://%s:%d/caregiver" % ("<this-pc-ip>" if args.host == "0.0.0.0"
                                                           else args.host, args.port))
    print("Patient: %s (%s)   Calibrated: %s   ESP32: %s   Firebase: %s\n" % (
        rt.name, rt.pid, rt.calib.ready, "simulated" if rt.hw.simulated else rt.hw.url,
        "on" if rt.fb.enabled else "off"))
    if args.host == "0.0.0.0":
        print("WARNING: serving on the LAN over plain HTTP - use only on a trusted network.\n")
    app.run(host=args.host, port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
