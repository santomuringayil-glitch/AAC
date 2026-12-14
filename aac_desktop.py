#!/usr/bin/env python3
"""
AAC Eye-Tracking Communication  --  ONE FILE (Tkinter + MediaPipe)
===================================================================

    pip install mediapipe opencv-python numpy pillow pyttsx3
    python aac_desktop.py                  # webcam 0
    python aac_desktop.py --camera 1       # another webcam
    python aac_desktop.py --list-cameras   # find the camera index that works
    python aac_desktop.py --width 640 --height 480    # if HD is slow on your PC (default is 1280x720)
    python aac_desktop.py --no-eye         # no camera: use arrow keys + Enter / mouse clicks
    python aac_desktop.py --record         # also record eye movement + selections to eye_log.csv
    python aac_desktop.py --core           # optional: use aac_system.py for voice / ESP32 room devices

Needs no other file.  The first start downloads Google's pretrained MediaPipe "Face Landmarker" model
(face_landmarker.task, ~4 MB) next to this script.  Offline?  Download it once from
https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task

How it works
    * ONE login (default  patient / patient123 , change LOGIN_USER / LOGIN_PASS below).
    * Select bar at the top:  [ Patient | Caregiver ].  Click it, or select it with your eyes.
    * Press E (or "Calibrate eyes") once: look at the 16 red dots (~35 s).  Then
         - the ORANGE highlight follows your eyes (Pointer mode),  or
         - look LEFT / RIGHT / UP / DOWN to step the highlight (Step mode, steadier on cheap webcams),
      and CLOSE YOUR EYES SLOWLY (about 1 second, slower than a normal blink) to select the highlighted
      option - ONE slow close is enough.  Normal blinks are ignored.  (B switches to "double blink" select.)
    * Highlight drifting after you moved?  Press Z and look at the middle dot: re-centres in 3 seconds.
    * Every selection is spoken aloud and appears at the TOP of the caregiver's inbox (newest first).
      The caregiver page scrolls (mouse wheel / scrollbar / Up-Down keys).

Keys: E calibrate eyes | Z re-centre | M pointer/step mode | B slow-blink / double-blink select |
      [ ] shorter / longer slow-blink time | arrows move the highlight | Enter or Space select |
      F11 full screen | Esc cancel calibration / leave full screen
Edit the menu without touching the code: put a menu.json next to this file:
      [{"category": "Needs", "label": "I need water"}, {"category": "Room", "label": "Fan", "device": "fan"},
       {"category": "People", "label": "Call the nurse", "urgent": true}]
Educational prototype, not a certified medical device.
"""

import argparse
import csv
import json
import logging
import math
import os
import queue
import sys
import threading
import time
import urllib.request
from collections import deque
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np

try:
    from PIL import Image, ImageOps, ImageTk
except ImportError:
    sys.exit("Pillow is required:  pip install pillow")

try:
    import winsound
except ImportError:          # not Windows
    winsound = None

log = logging.getLogger("aac")
HERE = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------------------------- settings
LOGIN_USER = os.environ.get("AAC_USER", "patient")      # ONE login for patient and caregiver
LOGIN_PASS = os.environ.get("AAC_PASS", "patient123")

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/"
             "float16/1/face_landmarker.task")
MODEL_FILE = os.path.join(HERE, "face_landmarker.task")
CAL_FILE = os.path.join(HERE, "eye_calibration.json")

# eye tracking tuning
CLOSE_DELTA, OPEN_DELTA = 0.35, 0.20   # eyes count as closed at (open-level + 0.35), open again below (+0.20)
UPDATE_DELTA = 0.18                    # gaze point only updates while the eyes are open enough
HOLD_DEFAULT = 0.70                    # SLOW BLINK: keep the eyes closed this long (s) to select. Normal blinks are ~0.1-0.4 s
HOLD_RANGE = (0.40, 1.50)              # range of the slider / [ ] keys
BLINK_MIN, BLINK_MAX = 0.06, 0.60      # DOUBLE BLINK mode: length (s) of each of the two blinks
DOUBLE_GAP = 1.2                       # DOUBLE BLINK mode: 2nd blink must START within this many seconds of the 1st
BLINK_LOCK = 1.0                       # no new select for this long after a select
FACE_LOST_AS_CLOSED = 2.0              # eyes shut can hide the face: up to this long it still counts as "closed"
TARGET_DWELL = 0.10                    # the highlight only jumps after the gaze stayed on a new option this long (s)
CAL_SETTLE, MIN_SAMPLES = 0.35, 6      # calibration: settle time per dot, samples needed per dot
FEATURE_FLOOR = np.array([0.05, 0.05, 0.02, 0.02, 0.06, 0.06, 0.02, 0.02])
FEATURE_NAMES = ["h_blend", "v_blend", "h_iris", "v_iris", "yaw", "pitch", "nose_x", "nose_y"]
IRIS_A, IRIS_B = 468, 473                                       # MediaPipe iris centres
EYE_A = dict(outer=33, inner=133, up=159, down=145)
EYE_B = dict(outer=263, inner=362, up=386, down=374)
# 16 calibration dots (4 x 4) as (x, y) fractions of the window; Z re-centres with just the middle dot
EYE_CAL_POINTS = [(x, y) for y in (0.08, 0.36, 0.64, 0.92) for x in (0.06, 0.35, 0.65, 0.94)]

# look
F = "Segoe UI"
CAM_W, CAM_H = 380, 214
RESAMPLE = getattr(Image, "Resampling", Image).BILINEAR
C = dict(ink="#1f2933", muted="#687585", line="#dce2e8", paper="#ffffff", page="#f4f6f7",
         accent="#275d8f", accent_soft="#eef5fa", success="#2f7653", success_soft="#e6f4ec",
         warning="#8a641e", warning_soft="#fff8e8", danger="#a52d2d", danger_soft="#fff1f1",
         dark="#171b20", box="#fafafa", orange="#e07b00", orange_soft="#fff4e0")
ROLES = ("patient", "caregiver")
ROLE_TEXT = {"patient": "Patient", "caregiver": "Caregiver"}

# the patient's menu: 21 options = 3 columns x 7 rows
OPTIONS = [
    dict(category="Needs", label="I need water"), dict(category="Needs", label="I am hungry"),
    dict(category="Needs", label="I need the toilet"), dict(category="Needs", label="I need my medicine"),
    dict(category="Comfort", label="I am in pain", urgent=True), dict(category="Comfort", label="I am too hot"),
    dict(category="Comfort", label="I am too cold"), dict(category="Comfort", label="Please change my position"),
    dict(category="Room", label="Room light", device="light"), dict(category="Room", label="Fan", device="fan"),
    dict(category="Feelings", label="I am happy"), dict(category="Feelings", label="I feel sad"),
    dict(category="Feelings", label="I am scared"), dict(category="Feelings", label="I am tired"),
    dict(category="People", label="Call my family"), dict(category="People", label="Call the nurse", urgent=True),
    dict(category="People", label="Call the doctor", urgent=True),
    dict(category="Answers", label="Yes"), dict(category="Answers", label="No"),
    dict(category="Answers", label="Thank you"), dict(category="Answers", label="Please wait"),
]


def load_options():
    try:
        with open(os.path.join(HERE, "menu.json"), encoding="utf-8") as f:
            data = json.load(f)
        opts = [dict(category=str(o.get("category", "")), label=str(o["label"]), device=o.get("device"),
                     urgent=bool(o.get("urgent"))) for o in data]
        if opts:
            return opts
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return [dict(o) for o in OPTIONS]


# ----------------------------------------------------------------------------------- voice + room devices
class Backend:
    """Voice output, room devices and the activity log.  Standalone by default; with --core the voice and
    the ESP32 devices are handled by aac_system.py instead (its Runtime is used without its camera)."""

    def __init__(self, use_core=False, tts=True):
        self.rt, self.voice_ok = None, False
        self.devices = {"light": "off", "fan": "off"}
        self.events = deque(maxlen=300)                 # (timestamp, level, text), newest first
        self._q = queue.Queue()
        if use_core:
            import aac_system as core
            self.rt = core.Runtime(sim=True, tts=tts)
            self.rt.speaker.start()
            self.rt.commands.start()
            self.rt.hw.start_polling()
            self.rt.fb.start()
            self.voice_ok = tts
        elif tts:
            threading.Thread(target=self._tts_loop, name="tts", daemon=True).start()

    @property
    def hardware(self):
        return "aac_system (ESP32)" if self.rt else "Standalone (simulated)"

    def _tts_loop(self):
        try:
            import pyttsx3
            engine = pyttsx3.init()
            self.voice_ok = True
        except Exception as exc:  # noqa: BLE001
            log.warning("voice unavailable (pip install pyttsx3): %s", exc)
            return
        while True:
            text = self._q.get()
            try:
                engine.say(text)
                engine.runAndWait()
            except Exception:  # noqa: BLE001
                log.exception("speech failed")

    def say(self, text):
        try:
            if self.rt:
                self.rt.speaker.say(text)
            else:
                self._q.put(text)
        except Exception:  # noqa: BLE001
            log.exception("say failed")

    def state(self, dev):
        try:
            return self.rt.hw.state.get(dev) if self.rt else self.devices.get(dev)
        except Exception:  # noqa: BLE001
            return None

    def device(self, dev, on):
        self.devices[dev] = "on" if on else "off"
        if self.rt:
            try:
                self.rt.commands.submit("%s_%s" % (dev, "on" if on else "off"), None, by="caregiver")
            except Exception:  # noqa: BLE001
                log.exception("device command failed")

    def sos(self):
        if self.rt:
            try:
                self.rt.raise_sos("patient screen button")
            except Exception:  # noqa: BLE001
                log.exception("sos failed")

    def ack_sos(self):
        if self.rt:
            try:
                self.rt.commands.submit("sos_acknowledge", None, by="caregiver")
            except Exception:  # noqa: BLE001
                log.exception("ack failed")

    def log_event(self, kind, text, level="info"):
        self.events.appendleft((time.time(), level, text))
        if self.rt:
            try:
                self.rt.log_event(kind, text)
            except Exception:  # noqa: BLE001
                pass


# ----------------------------------------------------------------------------------- eye tracking
def ensure_model(path=MODEL_FILE):
    if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
        return path
    log.info("Downloading the MediaPipe face model (one time, ~4 MB)...")
    tmp = path + ".part"
    try:
        urllib.request.urlretrieve(MODEL_URL, tmp)
        os.replace(tmp, path)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("could not download face_landmarker.task (%s). Download it manually from %s "
                           "and put it next to aac_desktop.py" % (exc, MODEL_URL))
    return path


def open_camera(index, width=1280, height=720):
    """HD + MJPEG (30 fps) when the camera allows it, else 640x480. Checks that frames really arrive."""
    import cv2
    backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, None] if os.name == "nt" else [None]
    sizes = [(width, height)] + ([(640, 480)] if (width, height) != (640, 480) else [])
    for be in backends:
        cap = cv2.VideoCapture(index) if be is None else cv2.VideoCapture(index, be)
        if not cap.isOpened():
            cap.release()
            continue
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        for (w, h) in sizes:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            cap.set(cv2.CAP_PROP_FPS, 30)
            for _ in range(15):
                ok, frame = cap.read()
                if ok and frame is not None and frame.shape[1] >= 320:
                    return cap
                time.sleep(0.05)
        cap.release()
    raise RuntimeError("camera %s gives no frames. Close other programs that use it (Zoom, Teams, the Camera "
                       "app) or try another index:  python aac_desktop.py --list-cameras" % index)


def list_cameras():
    import cv2
    print("Looking for cameras 0-4 ...")
    for i in range(5):
        try:
            cap = open_camera(i)
            ok, frame = cap.read()
            print("  camera %d: OK  %s" % (i, "%dx%d" % (frame.shape[1], frame.shape[0]) if ok else ""))
            cap.release()
        except Exception:  # noqa: BLE001
            print("  camera %d: not available" % i)


def _eye_ratio(lm, iris, e, w, h):
    xo, xi = lm[e["outer"]].x * w, lm[e["inner"]].x * w
    width = abs(xo - xi) or 1e-6
    cx = (xo + xi) / 2
    cy = (lm[e["up"]].y + lm[e["down"]].y) / 2 * h
    return (lm[iris].x * w - cx) / width, (lm[iris].y * h - cy) / width


def _ear(lm, e, w, h):
    """Eye aspect ratio: lid opening / eye width (about 0.25-0.3 open, below 0.1 closed)."""
    width = abs(lm[e["outer"]].x - lm[e["inner"]].x) * w or 1e-6
    return abs(lm[e["down"]].y - lm[e["up"]].y) * h / width


def extract_features(res, w, h):
    """(8 gaze features, blink score from blendshapes, eye aspect ratio) from one Face Landmarker result."""
    if not res.face_landmarks:
        return None
    lm = res.face_landmarks[0]
    if len(lm) < 478:
        return None
    bs = {c.category_name: c.score for c in (res.face_blendshapes[0] if res.face_blendshapes else [])}

    def g(name):
        return float(bs.get(name, 0.0))

    down = (g("eyeLookDownLeft") + g("eyeLookDownRight")) / 2
    # looking down makes the eyelids lower a little: subtract that so a glance at the bottom row is not a blink
    blink = max(0.0, (g("eyeBlinkLeft") + g("eyeBlinkRight")) / 2 - 0.3 * down)
    h_bs = ((g("eyeLookInLeft") + g("eyeLookOutRight")) - (g("eyeLookOutLeft") + g("eyeLookInRight"))) / 2
    v_bs = (down - (g("eyeLookUpLeft") + g("eyeLookUpRight")) / 2)
    ha, va = _eye_ratio(lm, IRIS_A, EYE_A, w, h)
    hb, vb = _eye_ratio(lm, IRIS_B, EYE_B, w, h)
    yaw = pitch = 0.0
    mats = getattr(res, "facial_transformation_matrixes", None)
    if mats is not None and len(mats):
        r = np.asarray(mats[0], dtype=float)[:3, :3]
        yaw = math.atan2(r[0, 2], r[2, 2])
        pitch = math.atan2(-r[1, 2], math.hypot(r[0, 2], r[2, 2]))
    x = np.array([h_bs, v_bs, (ha + hb) / 2, (va + vb) / 2, yaw, pitch, lm[1].x, lm[1].y], dtype=float)
    return x, blink, (_ear(lm, EYE_A, w, h) + _ear(lm, EYE_B, w, h)) / 2


# ---- calibration model: ridge regression, the best of 3 feature sets chosen by leave-one-dot-out error
def feat_vec(x, kind):
    x = np.asarray(x, float)
    if kind == 0:                               # 6 linear features
        return x[:6]
    if kind == 1:                               # + head position in the image
        return x
    g = x[:4]                                   # kind 2: 6 linear + quadratic terms (screen edges curve)
    return np.concatenate([x[:6], [g[i] * g[j] for i in range(4) for j in range(i, 4)]])


def _floors(kind):
    if kind == 0:
        return FEATURE_FLOOR[:6]
    if kind == 1:
        return FEATURE_FLOOR
    return np.concatenate([FEATURE_FLOOR[:6], np.full(10, 0.01)])


def _ridge(F, Y, kind, lam):
    mu, ym = F.mean(0), Y.mean(0)
    sd = np.maximum(F.std(0), _floors(kind))
    Z = (F - mu) / sd
    W = np.linalg.solve(Z.T @ Z + lam * np.eye(F.shape[1]), Z.T @ (Y - ym))
    return {"kind": kind, "mu": mu, "sd": sd, "W": W, "ym": ym}


def predict(model, x):
    z = np.clip((feat_vec(x, int(model["kind"])) - model["mu"]) / model["sd"], -4, 4)
    return z @ model["W"] + model["ym"]


def fit_model(X, Y, groups=None):
    """X: rows of 8 features, Y: (u, v) targets, groups: which calibration dot each row belongs to."""
    X, Y = np.asarray(X, float), np.asarray(Y, float)
    groups = np.arange(len(X)) if groups is None else np.asarray(groups)
    best = None
    for kind in (0, 1, 2):
        F = np.array([feat_vec(x, kind) for x in X])
        for lam in (0.3, 1.0, 3.0, 10.0):
            errs = []
            for gid in np.unique(groups):
                tr = groups != gid
                if tr.sum() < 4:
                    continue
                m = _ridge(F[tr], Y[tr], kind, lam)
                pred = np.array([predict(m, x) for x in X[~tr]])
                errs.append(((pred - Y[~tr]) ** 2).sum(1))
            if errs:
                cv = float(np.sqrt(np.concatenate(errs).mean()))
                if best is None or cv < best[0]:
                    best = (cv, kind, lam)
    cv, kind, lam = best if best else (1.0, 0, 3.0)
    m = _ridge(np.array([feat_vec(x, kind) for x in X]), Y, kind, lam)
    m["cv"] = cv
    return m


def model_to_json(m):
    return {k: (np.asarray(v).tolist() if isinstance(v, np.ndarray) else v) for k, v in m.items()}


def model_from_json(d):
    m = {k: (np.asarray(v, float) if isinstance(v, list) else v) for k, v in d.items()}
    m["kind"] = int(m["kind"])
    if m["W"].shape[1] != 2 or len(m["mu"]) != len(feat_vec(np.zeros(8), m["kind"])):
        raise ValueError("saved calibration does not match")
    return m


class OneEuro:
    """One-Euro filter: very steady while you look at something, but follows quickly when you look elsewhere."""

    def __init__(self, min_cutoff=0.5, beta=1.0, dcut=1.0):
        self.min_cutoff, self.beta, self.dcut = min_cutoff, beta, dcut
        self.reset()

    def reset(self):
        self.t, self.x, self.dx = None, None, np.zeros(2)

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        x = np.asarray(x, float)
        if self.t is None:
            self.t, self.x = t, x
            return x
        dt = max(t - self.t, 1e-3)
        self.t = t
        self.dx = self._alpha(self.dcut, dt) * ((x - self.x) / dt) + (1 - self._alpha(self.dcut, dt)) * self.dx
        cutoff = self.min_cutoff + self.beta * float(np.linalg.norm(self.dx))
        a = self._alpha(cutoff, dt)
        self.x = a * x + (1 - a) * self.x
        return self.x


class EyeTracker(threading.Thread):
    """Own camera thread: Face Landmarker -> gaze point (u, v in 0..1 of the window) + select events.

    Select = ONE SLOW BLINK (eyes closed longer than a normal blink, default 0.7 s)  or  DOUBLE BLINK."""

    def __init__(self, camera_index=0, record_path=None, width=1280, height=720):
        super().__init__(name="EyeTracker", daemon=True)
        self.camera_index, self.record_path, self.width, self.height = camera_index, record_path, width, height
        self.lock = threading.RLock()
        self._stop_evt = threading.Event()
        self.cap = self.landmarker = self.mp = None
        self.error, self.ready, self.frame_size = None, False, None
        self.model, self.offset, self.filter = None, np.zeros(2), OneEuro()
        self.face, self.blink, self.base, self.ear_base = False, 0.0, 0.10, 0.28
        self.closed, self.close_t, self.fired, self.last_seen = False, 0.0, False, 0.0
        self.select_mode, self.hold_time = "slow", HOLD_DEFAULT
        self.last_blink, self.blink_count = 0.0, 0
        self.pointer = None
        self.blinks, self.lock_until = [], 0.0
        self.events = deque(maxlen=16)
        self.cal = {"active": False, "index": 0, "total": 0, "target": None, "message": "", "recenter": False}
        self._cal, self.last_cal_message = None, ""
        self.hover_label, self._note = "", ""
        self.fps, self._fc, self._f0, self._n = 0.0, 0, time.monotonic(), 0
        self.last_frame_t, self.bright, self.face_w = 0.0, 128.0, 0.0
        self.preview, self.preview_n = None, 0
        self._csv, self._csv_w, self._rows = None, None, 0

    # ---- public (thread-safe) ----
    def snapshot(self):
        with self.lock:
            return {"ready": self.ready, "error": self.error, "face": self.face, "blink": self.blink,
                    "closed": self.closed, "pointer": self.pointer, "calibrated": self.model is not None,
                    "cal": dict(self.cal), "cal_message": self.last_cal_message, "fps": self.fps,
                    "frame_size": self.frame_size, "last_frame": self.last_frame_t,
                    "bright": self.bright, "face_w": self.face_w, "select_mode": self.select_mode,
                    "hold": self.hold_time, "last_blink": self.last_blink, "blink_count": self.blink_count,
                    "close_dur": (time.monotonic() - self.close_t) if self.closed else 0.0,
                    "accuracy": float(self.model["cv"]) if self.model is not None and "cv" in self.model else None}

    def pop_events(self):
        with self.lock:
            out = list(self.events)
            self.events.clear()
            return out

    def set_select(self, mode=None, hold=None):
        with self.lock:
            if mode in ("slow", "double"):
                self.select_mode, self.blinks = mode, []
            if hold is not None:
                self.hold_time = min(max(float(hold), HOLD_RANGE[0]), HOLD_RANGE[1])

    def set_hover_label(self, label):
        with self.lock:
            self.hover_label = label or ""

    def note(self, text):
        with self.lock:
            self._note = text

    def start_calibration(self, points, prep=1.0, hold=1.2, recenter=False):
        """points = list of (u, v) fractions of the window; the GUI draws a dot at cal['target'].
        recenter=True keeps the model and only corrects its offset (fixes drift in ~3 s)."""
        with self.lock:
            if recenter and self.model is None:
                return
            self._cal = {"points": list(points), "i": 0, "t0": time.monotonic(), "prep": prep, "hold": hold,
                         "buf": [], "X": [], "Y": [], "G": [], "recenter": recenter}
            self.cal.update(active=True, index=1, total=len(points), target=points[0],
                            message="look at the red dot", recenter=recenter)
            self.last_cal_message = ""

    def cancel_calibration(self):
        with self.lock:
            self._cal = None
            self.cal.update(active=False, target=None)
            self.last_cal_message = "Eye calibration cancelled."

    def reset_calibration(self):
        with self.lock:
            self.model, self.pointer, self.offset = None, None, np.zeros(2)
            self.filter.reset()
        try:
            os.remove(CAL_FILE)
        except OSError:
            pass

    def save_calibration(self, path=CAL_FILE):
        with self.lock:
            if self.model is None:
                return
            with open(path, "w") as f:
                json.dump(model_to_json(self.model), f)

    def load_calibration(self, path=CAL_FILE):
        try:
            with open(path) as f:
                m = model_from_json(json.load(f))
            with self.lock:
                self.model = m
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def shutdown(self):
        self._stop_evt.set()

    # ---- thread ----
    def _load(self):
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision
            import cv2  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("%s - run:  pip install mediapipe opencv-python  (Python 3.9-3.12)" % exc)
        opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=ensure_model()),
            running_mode=vision.RunningMode.VIDEO, num_faces=1,
            output_face_blendshapes=True, output_facial_transformation_matrixes=True,
            min_face_detection_confidence=0.5, min_face_presence_confidence=0.5, min_tracking_confidence=0.5)
        self.landmarker = vision.FaceLandmarker.create_from_options(opts)
        self.mp = mp
        self.cap = open_camera(self.camera_index, self.width, self.height)

    def run(self):
        try:
            self._load()
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                self.error = str(exc)
            log.error("eye tracker could not start: %s", exc)
            return
        import cv2
        with self.lock:
            self.ready = True
        last_ms, fails = 0, 0
        while not self._stop_evt.is_set():
            ok, frame = self.cap.read()
            if not ok or frame is None:
                fails += 1
                if fails > 150:
                    with self.lock:
                        self.error = "the camera stopped sending frames"
                    break
                time.sleep(0.02)
                continue
            fails = 0
            try:
                h, w = frame.shape[:2]
                self._n += 1
                if self.frame_size is None:
                    self.frame_size = (w, h)
                    log.info("camera frames: %dx%d", w, h)
                if self._n % 10 == 0:
                    self.bright = float(frame[::8, ::8].mean())
                ts = max(int(time.monotonic() * 1000), last_ms + 1)
                last_ms = ts
                img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                    data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                res = self.landmarker.detect_for_video(img, ts)
                lms = res.face_landmarks[0] if res.face_landmarks else None
                self.face_w = abs(lms[454].x - lms[234].x) if lms else 0.0
                self.preview = self._make_preview(frame, lms)
                self.preview_n += 1
                self.last_frame_t = time.monotonic()
                self._ingest(extract_features(res, w, h), time.monotonic())
            except Exception:  # noqa: BLE001
                log.exception("eye frame failed")
                time.sleep(0.05)
        for closer in (getattr(self.landmarker, "close", None), getattr(self.cap, "release", None),
                       getattr(self._csv, "close", None)):
            try:
                if closer:
                    closer()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _make_preview(frame, lms):
        import cv2
        h, w = frame.shape[:2]
        sw, sh = 380, max(1, int(h * 380 / w))
        small = cv2.resize(frame, (sw, sh))
        if lms:
            for idx in (IRIS_A, IRIS_B):
                cv2.circle(small, (int(lms[idx].x * sw), int(lms[idx].y * sh)), 3, (0, 140, 255), -1)
            for e in (EYE_A, EYE_B):
                for k in e.values():
                    cv2.circle(small, (int(lms[k].x * sw), int(lms[k].y * sh)), 2, (80, 220, 80), -1)
        return cv2.cvtColor(cv2.flip(small, 1), cv2.COLOR_BGR2RGB)          # mirrored, like a mirror

    # ---- one frame of logic: feats = (x[8], blink, ear) or (x, blink) or None ----
    def _ingest(self, feats, now):
        with self.lock:
            self._fc += 1
            if now - self._f0 >= 1.0:
                self.fps, self._fc, self._f0 = self._fc / (now - self._f0), 0, now
            event, x, blink = "", None, 1.0
            if feats is None:
                self.face = False
                lost = now - self.last_seen
                if lost < FACE_LOST_AS_CLOSED and (self.closed or self.blink >= self.base + 0.15):
                    self.blink = 1.0                      # closing the eyes can make the face disappear: still "closed"
                    event = self._blink_step(1.0, now)
                else:
                    self.closed, self.fired, self.blinks = False, False, []
                if lost > 0.5:
                    self.pointer = None
                    self.filter.reset()
                if self._cal:
                    self._cal_step(None, 1.0, now)
            else:
                x, bs = feats[0], feats[1]
                ear = feats[2] if len(feats) > 2 else None
                self.last_seen, self.face = now, True
                blink = bs
                if ear is not None:                       # fuse: lids physically shut also counts
                    if bs < 0.25 and not self.closed:
                        self.ear_base = min(0.5, max(0.12, self.ear_base + 0.02 * (ear - self.ear_base)))
                    blink = max(bs, min(1.0, max(0.0, (self.ear_base - ear) / (self.ear_base * 0.85))))
                self.blink = blink
                event = self._blink_step(blink, now)
                if self._cal:
                    self._cal_step(x, blink, now)
                if self.model is not None and not self.closed and blink < self.base + UPDATE_DELTA:
                    raw = np.clip(predict(self.model, x) + self.offset, -0.2, 1.2)
                    cur = self.filter(raw, now)
                    self.pointer = (float(cur[0]), float(cur[1]))
            self._record(now, x, blink, event)

    def _blink_step(self, blink, now):
        """Blink state machine. Returns a short text for the recording (BLINK / SLOW_CLOSE / DOUBLE_BLINK)."""
        close_t, open_t = min(0.85, self.base + CLOSE_DELTA), self.base + OPEN_DELTA
        if not self.closed:
            if blink < 0.5:                               # learn this person's "eyes open" level
                self.base = min(0.45, max(0.02, self.base + 0.02 * (blink - self.base)))
            if blink >= close_t:
                self.closed, self.close_t, self.fired = True, now, False
            return ""
        dur = now - self.close_t
        if blink <= open_t:                               # eyes opened again
            self.closed = False
            was_fired, self.fired = self.fired, False
            if was_fired or dur < BLINK_MIN:
                return ""
            self.last_blink, self.blink_count = dur, self.blink_count + 1
            if self.select_mode == "double":
                if dur > BLINK_MAX:
                    self.blinks = []
                elif now >= self.lock_until:
                    self.blinks = [b for b in self.blinks if self.close_t - b <= DOUBLE_GAP] + [self.close_t]
                    if len(self.blinks) >= 2:
                        first = self.blinks[0]
                        self.blinks, self.lock_until = [], now + BLINK_LOCK
                        self.events.append({"type": "select", "t": now, "t_first": first})
                        return "DOUBLE_BLINK"
            return "BLINK %.2fs" % dur
        if self.select_mode == "slow" and not self.fired and dur >= self.hold_time:
            self.fired = True                             # fires once, while the eyes are still shut
            self.last_blink = dur
            if now >= self.lock_until:
                self.lock_until = now + BLINK_LOCK
                self.events.append({"type": "select", "t": now, "t_first": self.close_t})
                return "SLOW_CLOSE %.2fs" % dur
        return ""

    def _cal_step(self, x, blink, now):
        c = self._cal
        pts, i = c["points"], c["i"]
        t = now - c["t0"]
        self.cal.update(index=i + 1, target=pts[i])
        if t < c["prep"]:
            self.cal["message"] = "look at the red dot"
            return
        self.cal["message"] = "keep looking at it, head still"
        if x is not None and blink < self.base + UPDATE_DELTA and t >= c["prep"] + CAL_SETTLE:
            c["buf"].append(x)
        if t < c["prep"] + c["hold"]:
            return
        if len(c["buf"]) < MIN_SAMPLES:                           # no face / eyes closed: repeat this dot
            c["t0"], c["buf"] = now, []
            self.cal["message"] = "face not detected - look at the red dot"
            return
        arr = np.array(c["buf"])
        for chunk in np.array_split(arr, 3 if len(arr) >= 9 else 1):       # 3 rows per dot = more training data
            c["X"].append(np.median(chunk, axis=0))
            c["Y"].append(pts[i])
            c["G"].append(i)
        c["i"], c["t0"], c["buf"] = i + 1, now, []
        if c["i"] >= len(pts):
            self._finish_calibration()

    def _finish_calibration(self):
        c, self._cal = self._cal, None
        self.cal.update(active=False, target=None, recenter=False)
        if c["recenter"] and self.model is not None:
            pred = np.mean([predict(self.model, x) for x in c["X"]], axis=0)
            self.offset = np.asarray(c["Y"][0], float) - pred
            self.filter.reset()
            self.last_cal_message = "Re-centred (the whole calibration is kept)."
            return
        model = fit_model(c["X"], c["Y"], c["G"])
        self.model, self.pointer, self.offset = model, None, np.zeros(2)
        self.filter.reset()
        cv = model["cv"]
        self.last_cal_message = ("Eye calibration done (typical error %.0f%% of the window, kind %d)." %
                                 (cv * 100, model["kind"]) +
                                 ("" if cv < 0.25 else " Poor - add light in front of you, keep your head still "
                                                       "and redo it (E)."))
        log.info(self.last_cal_message)
        try:
            self.save_calibration()
        except OSError:
            pass

    def _record(self, now, x, blink, event):
        if not self.record_path:
            return
        try:
            if self._csv is None:
                self._csv = open(self.record_path, "w", newline="")
                self._csv_w = csv.writer(self._csv)
                self._csv_w.writerow(["time", "face", "blink", "closed"] + FEATURE_NAMES + ["u", "v", "hover", "event"])
            p = self.pointer or ("", "")
            ev = ";".join(s for s in (event, self._note) if s)
            self._note = ""
            self._csv_w.writerow(["%.3f" % now, int(x is not None), "%.3f" % blink, int(self.closed)]
                                 + (["%.4f" % v for v in x] if x is not None else [""] * len(FEATURE_NAMES))
                                 + [p[0] if p[0] == "" else "%.4f" % p[0], p[1] if p[1] == "" else "%.4f" % p[1],
                                    self.hover_label, ev])
            self._rows += 1
            if self._rows % 30 == 0:
                self._csv.flush()
        except OSError:
            self.record_path = None


# ----------------------------------------------------------------------------------- small widgets
def mk_panel(parent):
    return tk.Frame(parent, bg=C["paper"], highlightbackground=C["line"], highlightthickness=1, padx=14, pady=12)


def title_row(parent, number, title, tag="", tag_color=None):
    row = tk.Frame(parent, bg=C["paper"])
    row.pack(fill="x", pady=(0, 10))
    tk.Label(row, text=number, font=(F, 8), fg="#8b96a1", bg=C["paper"]).pack(side="left")
    tk.Label(row, text=title, font=(F, 12, "bold"), fg=C["ink"], bg=C["paper"]).pack(side="left", padx=(8, 0))
    if tag:
        tk.Label(row, text=tag, font=(F, 8, "bold"), fg=tag_color or C["muted"], bg=C["paper"]).pack(side="right")
    return row


def mk_button(parent, text, command, kind="secondary", **kw):
    if kind == "primary":
        bg, fg, border, active = C["accent"], "#ffffff", C["accent"], "#1e4c77"
    elif kind == "danger":
        bg, fg, border, active = C["paper"], C["danger"], C["danger"], C["danger_soft"]
    else:
        bg, fg, border, active = C["paper"], C["ink"], C["line"], "#eef1f3"
    return tk.Button(parent, text=text, command=command, font=(F, 10, "bold"), bg=bg, fg=fg,
                     activebackground=active, activeforeground=fg, relief="solid", bd=1,
                     highlightbackground=border, cursor="hand2", padx=12, pady=6,
                     disabledforeground="#9aa5b1", **kw)


def stat_box(parent, caption, col):
    box = tk.Frame(parent, bg=C["box"], highlightbackground=C["line"], highlightthickness=1, padx=8, pady=6)
    box.grid(row=0, column=col, sticky="nsew", padx=2)
    parent.columnconfigure(col, weight=1, uniform="stat")
    tk.Label(box, text=caption.upper(), font=(F, 7), fg=C["muted"], bg=C["box"]).pack(anchor="w")
    value = tk.Label(box, text="Checking", font=(F, 10, "bold"), fg=C["ink"], bg=C["box"], width=12, anchor="w")
    value.pack(anchor="w")
    return value


def check_row(parent, caption):
    row = tk.Frame(parent, bg=C["paper"])
    row.pack(fill="x")
    tk.Label(row, text=caption, font=(F, 9), fg=C["muted"], bg=C["paper"]).pack(side="left", pady=5)
    value = tk.Label(row, text="-", font=(F, 9, "bold"), fg=C["ink"], bg=C["paper"], anchor="e",
                     justify="right", wraplength=300)
    value.pack(side="right")
    tk.Frame(parent, bg=C["line"], height=1).pack(fill="x")
    return value


class ScrollFrame(tk.Frame):
    """A frame whose content scrolls vertically (scrollbar + mouse wheel handled by App.on_wheel)."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, yscrollincrement=24)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))

    def scroll(self, units):
        self.canvas.yview_scroll(units, "units")

    def to_top(self):
        self.canvas.yview_moveto(0)


# ----------------------------------------------------------------------------------- application
class App:
    def __init__(self, root, backend, eye, args):
        self.root, self.backend, self.eye, self.args = root, backend, eye, args
        self.options = load_options()
        self.fullscreen = bool(args.fullscreen)
        root.title("ET AAC - Eye-tracking communication")
        root.geometry("1280x760")
        root.minsize(1000, 600)
        try:
            root.state("zoomed")                       # Windows
        except tk.TclError:
            try:
                root.attributes("-zoomed", True)       # Linux
            except tk.TclError:
                pass
        root.configure(bg=C["page"])
        self.role, self.user, self.landing_visible = None, None, False
        self.messages = []                             # patient -> caregiver, oldest first
        self.tiles, self.photo, self.preview_n = [], None, -1
        self.eye_target, self.target_hist = None, deque(maxlen=150)
        self.flash, self.note = (None, 0.0), ("", 0.0)
        self.spoken_text = "Ready when you are."
        self.mode, self.step_next = "pointer", 0.0
        self.cand, self.cand_t = None, 0.0
        self.edot_kind, self.cal_label_on = None, False
        self.bar_key = self.alert_key = self.log_key = None
        self.cal_msg_seen = ""
        self.snap = dict(ready=False, error=None, face=False, blink=0.0, closed=False, pointer=None,
                         calibrated=False, cal=dict(active=False, index=0, total=0, target=None, message=""),
                         cal_message="", fps=0.0, frame_size=None, last_frame=0.0, bright=128.0, face_w=0.0,
                         select_mode="slow", hold=HOLD_DEFAULT, last_blink=0.0, blink_count=0, close_dur=0.0,
                         accuracy=None)
        self.eye_var = tk.BooleanVar(value=True)
        self._style()
        self._build()
        root.bind("<KeyPress>", self.on_key)
        root.bind_all("<MouseWheel>", self.on_wheel)
        root.bind_all("<Button-4>", self.on_wheel)     # Linux wheel
        root.bind_all("<Button-5>", self.on_wheel)
        root.attributes("-fullscreen", self.fullscreen)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.tick_ui)
        root.after(40, self.tick_video)
        root.after(60, self.tick_eye)

    def on_close(self):
        if self.eye:
            self.eye.shutdown()
        self.root.destroy()

    # ---- look
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Horizontal.TProgressbar", troughcolor="#e7ebef", background=C["accent"],
                     bordercolor="#e7ebef", lightcolor=C["accent"], darkcolor=C["accent"])

    # ---- layout
    def _build(self):
        top = tk.Frame(self.root, bg=C["paper"], highlightbackground=C["line"], highlightthickness=1,
                       padx=22, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="AAC", font=(F, 9, "bold"), fg=C["accent"], bg=C["paper"],
                 highlightbackground="#bcc9d4", highlightthickness=1, width=5, height=2).pack(side="left")
        names = tk.Frame(top, bg=C["paper"])
        names.pack(side="left", padx=12)
        tk.Label(names, text="ET AAC", font=(F, 8, "bold"), fg=C["muted"], bg=C["paper"]).pack(anchor="w")
        self.title_lbl = tk.Label(names, text="Patient communication", font=(F, 15, "bold"), fg=C["ink"],
                                  bg=C["paper"])
        self.title_lbl.pack(anchor="w")
        self.sys_lbl = tk.Label(top, text="\u25cf Starting", font=(F, 10), fg=C["muted"], bg=C["paper"])
        self.sys_lbl.pack(side="right")
        mk_button(top, "Sign out", self.sign_out).pack(side="right", padx=(0, 18))
        self.user_lbl = tk.Label(top, text="", font=(F, 10), fg=C["muted"], bg=C["paper"])
        self.user_lbl.pack(side="right", padx=(0, 14))

        self._build_rolebar()

        # banner for new patient messages / emergencies (shown on every view, so it is never missed)
        self.alert = tk.Frame(self.root, bg=C["warning_soft"], highlightthickness=1,
                              highlightbackground=C["line"])
        self.alert_lbl = tk.Label(self.alert, font=(F, 11, "bold"), anchor="w", justify="left",
                                  padx=14, pady=8, bg=C["warning_soft"], fg=C["warning"])
        self.alert_lbl.pack(side="left", fill="x", expand=True)
        mk_button(self.alert, "Mark as read", self.mark_read).pack(side="right", padx=10, pady=4)

        self.nb = tk.Frame(self.root, bg=C["page"])
        self.nb.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        self.nb.rowconfigure(0, weight=1)
        self.nb.columnconfigure(0, weight=1)
        self.tab_p = tk.Frame(self.nb, bg=C["page"])
        self.tab_c = tk.Frame(self.nb, bg=C["page"])
        self.tab_p.grid(row=0, column=0, sticky="nsew")
        self.tab_c.grid(row=0, column=0, sticky="nsew")
        self.tab_p.tkraise()
        self._build_patient(self.tab_p)
        self._build_caregiver(self.tab_c)

        # gaze dot + calibration prompt live on top of everything
        self.edot = tk.Canvas(self.root, width=22, height=22, highlightthickness=0, bd=0, bg=C["page"])
        self.edot_oval = self.edot.create_oval(2, 2, 20, 20, fill=C["orange"], outline="#ffffff", width=2)
        self.cal_label = tk.Label(self.root, font=(F, 16, "bold"), fg=C["danger"], bg=C["paper"], padx=18, pady=8,
                                  highlightbackground=C["danger"], highlightthickness=2)
        self._build_landing()
        self.show_landing()

    def _build_rolebar(self):
        bar = tk.Frame(self.root, bg=C["page"], padx=22, pady=8)
        bar.pack(fill="x")
        tk.Label(bar, text="SWITCH VIEW", font=(F, 8, "bold"), fg=C["muted"], bg=C["page"]).pack(side="left")
        seg = tk.Frame(bar, bg=C["line"], padx=1, pady=1)
        seg.pack(side="left", padx=(12, 0))
        self.seg = {}
        for role in ROLES:
            lb = tk.Label(seg, text=ROLE_TEXT[role], font=(F, 12, "bold"), width=14, pady=7, cursor="hand2",
                          bd=0, highlightthickness=3)
            lb.pack(side="left")
            lb.bind("<Button-1>", lambda _e, r=role: self.set_role(r))
            self.seg[role] = lb
        self.eye_hint = tk.Label(bar, text="", font=(F, 10), fg=C["muted"], bg=C["page"], anchor="w")
        self.eye_hint.pack(side="left", padx=18)
        tk.Checkbutton(bar, text="Eye control", variable=self.eye_var, font=(F, 9), bg=C["page"],
                       activebackground=C["page"], fg=C["muted"], cursor="hand2").pack(side="right")
        self.mode_btn = mk_button(bar, "Mode: Pointer (M)", self.toggle_mode)
        self.mode_btn.pack(side="right", padx=(0, 12))
        self.sel_btn = mk_button(bar, "Select: Slow blink (B)", self.toggle_select)
        self.sel_btn.pack(side="right", padx=(0, 12))
        mk_button(bar, "Re-centre (Z)", self.start_recenter).pack(side="right", padx=(0, 12))
        mk_button(bar, "Calibrate eyes (E)", self.start_eye_cal, "primary").pack(side="right", padx=(0, 12))

    # ---- sign in (one login for both views)
    def _build_landing(self):
        self.landing = tk.Frame(self.root, bg=C["page"])
        centre = tk.Frame(self.landing, bg=C["page"])
        centre.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(centre, text="ET AAC SYSTEM", font=(F, 10, "bold"), fg=C["accent"], bg=C["page"]).pack()
        tk.Label(centre, text="Sign In", font=(F, 26, "bold"), fg=C["ink"], bg=C["page"]).pack(pady=(4, 4))
        tk.Label(centre, text="One login for the patient and the caregiver.", font=(F, 11), fg=C["muted"],
                 bg=C["page"]).pack(pady=(0, 20))
        card = tk.Frame(centre, bg=C["paper"], highlightbackground=C["line"], highlightthickness=2)
        card.pack()
        inner = tk.Frame(card, bg=C["paper"])
        inner.pack(fill="both", expand=True, padx=28, pady=26)
        tk.Label(inner, text="User ID / Username", font=(F, 9, "bold"), fg=C["ink"], bg=C["paper"]).pack(anchor="w")
        self.login_user, self.login_pw = tk.StringVar(), tk.StringVar()
        self.e_user = tk.Entry(inner, textvariable=self.login_user, font=(F, 12), relief="solid", bd=1, width=32)
        self.e_user.pack(fill="x", ipady=6, pady=(3, 12))
        tk.Label(inner, text="Password", font=(F, 9, "bold"), fg=C["ink"], bg=C["paper"]).pack(anchor="w")
        self.e_pw = tk.Entry(inner, textvariable=self.login_pw, font=(F, 12), relief="solid", bd=1, show="\u2022")
        self.e_pw.pack(fill="x", ipady=6, pady=(3, 6))
        self.login_err = tk.Label(inner, text="", font=(F, 9), fg=C["danger"], bg=C["paper"], wraplength=360,
                                  justify="left", anchor="w")
        self.login_err.pack(fill="x", pady=(0, 6))
        mk_button(inner, "Sign in", self.do_login, "primary").pack(fill="x", ipady=4, pady=(4, 14))
        tk.Label(inner, text="Login:  %s  /  %s" % (LOGIN_USER, LOGIN_PASS), font=(F, 9), fg=C["muted"],
                 bg=C["paper"]).pack(anchor="w")
        for e in (self.e_user, self.e_pw):
            e.bind("<Return>", lambda _e: self.do_login())

    def do_login(self):
        if self.login_user.get().strip() == LOGIN_USER and self.login_pw.get() == LOGIN_PASS:
            self.enter(self.login_user.get().strip())
        else:
            self.login_pw.set("")
            self.login_err.configure(text="Invalid User ID or password.")

    def show_landing(self):
        self.role, self.user, self.landing_visible = None, None, True
        self.login_user.set("")
        self.login_pw.set("")
        self.login_err.configure(text="")
        self.landing.place(x=0, y=0, relwidth=1, relheight=1)
        self.landing.lift()
        self.e_user.focus_set()

    def sign_out(self):
        if self.user:
            self.backend.log_event("auth", "Signed out: %s" % self.user)
        self.show_landing()

    def enter(self, username):
        self.landing_visible = False
        self.landing.place_forget()
        self.user = username
        self.backend.log_event("auth", "Signed in: %s" % username)
        self.user_lbl.configure(text="Signed in: %s" % username)
        self.bar_key = None
        self.set_role("patient")

    def set_role(self, role):
        if role not in ROLES or self.user is None:
            return
        changed = role != self.role
        self.role = role
        (self.tab_p if role == "patient" else self.tab_c).tkraise()
        self.title_lbl.configure(text="Patient communication" if role == "patient" else "Caregiver console")
        if changed:
            self.backend.log_event("auth", "Switched to %s view" % ROLE_TEXT[role])
            self.set_eye_target(None)
        if role == "caregiver":
            self.cg_scroll.to_top()
        self.bar_key = self.alert_key = None
        self.paint_rolebar()
        self.update_alert()
        self.root.focus_set()

    def paint_rolebar(self):
        unread = sum(1 for m in self.messages if not m["read"])
        hot = self.eye_target[1] if self.eye_target and self.eye_target[0] == "role" else None
        key = (self.role, hot, unread)
        if key == self.bar_key:
            return
        self.bar_key = key
        for role, lb in self.seg.items():
            active = role == self.role
            bg, fg = (C["accent"], "#ffffff") if active else (C["paper"], C["ink"])
            ring = C["orange"] if role == hot else bg
            text = ROLE_TEXT[role] + (" (%d)" % unread if role == "caregiver" and unread else "")
            lb.configure(text=text, bg=bg, fg=fg, highlightbackground=ring, highlightcolor=ring)

    # ---- patient view
    def _build_patient(self, p):
        p.columnconfigure(0, weight=0, minsize=CAM_W + 32)
        p.columnconfigure(1, weight=1)
        p.columnconfigure(2, weight=0, minsize=250)
        p.rowconfigure(1, weight=1)

        wel = tk.Frame(p, bg=C["page"])
        wel.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(4, 8))
        txt = tk.Frame(wel, bg=C["page"])
        txt.pack(side="left")
        tk.Label(txt, text="PATIENT", font=(F, 8, "bold"), fg=C["muted"], bg=C["page"]).pack(anchor="w")
        tk.Label(txt, text="Choose what you need", font=(F, 18, "bold"), fg=C["ink"], bg=C["page"]).pack(anchor="w")
        self.sub_lbl = tk.Label(txt, text="Look at an option (orange), then close your eyes slowly to select it.",
                                font=(F, 10), fg=C["muted"], bg=C["page"])
        self.sub_lbl.pack(anchor="w")
        card = tk.Frame(wel, bg=C["paper"], highlightbackground=C["line"], highlightthickness=1, padx=16, pady=8)
        card.pack(side="right")
        tk.Label(card, text="LOOKING AT", font=(F, 7), fg=C["muted"], bg=C["paper"]).pack(anchor="w")
        self.look_lbl = tk.Label(card, text="-", font=(F, 14, "bold"), fg=C["accent"], bg=C["paper"], width=22,
                                 anchor="w")
        self.look_lbl.pack(anchor="w")

        left = mk_panel(p)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        title_row(left, "01", "Eye control", "LIVE CAMERA", C["success"])
        box = tk.Frame(left, width=CAM_W, height=CAM_H, bg=C["dark"])
        box.pack()
        box.pack_propagate(False)
        self.cam = tk.Label(box, text="Starting camera...", fg="#ffffff", bg=C["dark"], font=(F, 10),
                            wraplength=CAM_W - 40)
        self.cam.pack(fill="both", expand=True)
        stats = tk.Frame(left, bg=C["paper"])
        stats.pack(fill="x", pady=8)
        self.st_face = stat_box(stats, "Face", 0)
        self.st_pos = stat_box(stats, "Position", 1)
        self.st_track = stat_box(stats, "Eye tracking", 2)
        row = tk.Frame(left, bg=C["paper"])
        row.pack(fill="x")
        tk.Label(row, text="Eyes", font=(F, 9), fg=C["muted"], bg=C["paper"]).pack(side="left")
        self.blink_txt = tk.Label(row, text="open", font=(F, 9, "bold"), fg=C["ink"], bg=C["paper"])
        self.blink_txt.pack(side="right")
        self.blink_bar = ttk.Progressbar(left, maximum=100)
        self.blink_bar.pack(fill="x", pady=(4, 8))
        self.fps_lbl = tk.Label(left, text="", font=(F, 8), fg=C["muted"], bg=C["paper"], anchor="w")
        self.fps_lbl.pack(fill="x")

        mid = mk_panel(p)
        mid.grid(row=1, column=1, sticky="nsew", padx=6)
        title_row(mid, "02", "Available choices", "LOOK + SLOW BLINK")
        self.grid_frame = tk.Frame(mid, bg=C["paper"])
        self.grid_frame.pack(fill="both", expand=True)
        self._build_tiles()
        spoken = tk.Frame(mid, bg="#f7f8f9", padx=12, pady=8)
        spoken.pack(fill="x", pady=(8, 0))
        tk.Label(spoken, text="Last spoken / activated", font=(F, 9), fg=C["muted"], bg="#f7f8f9").pack(anchor="w")
        self.spoken = tk.Label(spoken, text=self.spoken_text, font=(F, 13, "bold"), fg=C["ink"], bg="#f7f8f9",
                               anchor="w", justify="left", wraplength=560)
        self.spoken.pack(anchor="w")

        right = mk_panel(p)
        right.grid(row=1, column=2, sticky="nsew", padx=(6, 0))
        title_row(right, "03", "Room & emergency", "ALWAYS AVAILABLE")
        self.sos_btn = mk_button(right, "I NEED HELP NOW", self.sos, "danger")
        self.sos_btn.pack(side="bottom", fill="x", ipady=8)
        tk.Label(right, text="Room light and fan are in the menu. The help button is kept separate so it is "
                             "always easy to reach (you can select it with your eyes, too).",
                 font=(F, 9), fg=C["muted"], bg=C["paper"], wraplength=215, justify="left").pack(anchor="w")
        self.dev_light = self._device_box(right, "Room light")
        self.dev_fan = self._device_box(right, "Fan")

    def _device_box(self, parent, caption):
        box = tk.Frame(parent, bg=C["box"], highlightbackground=C["line"], highlightthickness=1, padx=10, pady=8)
        box.pack(fill="x", pady=(10, 0))
        tk.Label(box, text=caption.upper(), font=(F, 8), fg=C["muted"], bg=C["box"]).pack(anchor="w")
        value = tk.Label(box, text="OFF", font=(F, 14, "bold"), fg=C["ink"], bg=C["box"])
        value.pack(anchor="w")
        return value

    def _build_tiles(self):
        n = len(self.options)
        for c in range(3):
            self.grid_frame.columnconfigure(c, weight=1, uniform="col")
        for r in range((n + 2) // 3):
            self.grid_frame.rowconfigure(r, weight=1, uniform="row", minsize=44)
        for i, o in enumerate(self.options):
            r, c = divmod(i, 3)
            f = tk.Frame(self.grid_frame, bg=C["paper"], highlightbackground=C["line"], highlightthickness=2,
                         cursor="hand2")
            f.grid(row=r, column=c, sticky="nsew", padx=3, pady=2)
            cat = tk.Label(f, text=(o.get("category") or "").upper(), font=(F, 7, "bold"), fg=C["muted"],
                           bg=C["paper"], anchor="w")
            cat.pack(fill="x", padx=8, pady=(1, 0))
            lab = tk.Label(f, text=o["label"], font=(F, 11, "bold"), fg=C["ink"], bg=C["paper"], anchor="w",
                           justify="left", wraplength=200)
            lab.pack(fill="both", expand=True, padx=8, pady=(0, 2))
            for w in (f, cat, lab):                      # mouse click works too (caregiver / testing)
                w.bind("<Button-1>", lambda _e, i=i: self.activate(i, "mouse"))
            self.tiles.append((f, cat, lab))

    def paint_tile(self, i):
        f, cat, lab = self.tiles[i]
        flash = self.flash[0] == ("tile", i) and time.time() < self.flash[1]
        hot = self.eye_target == ("tile", i)
        if flash:
            bg, border, ccol = C["success_soft"], C["success"], C["success"]
        elif hot:
            bg, border, ccol = C["orange_soft"], C["orange"], C["orange"]
        else:
            bg, border, ccol = C["paper"], C["line"], C["muted"]
        f.configure(bg=bg, highlightbackground=border)
        cat.configure(bg=bg, fg=ccol)
        lab.configure(bg=bg)

    def paint_sos(self):
        hot = self.eye_target == ("sos", None)
        self.sos_btn.configure(bg=C["orange_soft"] if hot else C["paper"],
                               highlightbackground=C["orange"] if hot else C["danger"],
                               highlightthickness=3 if hot else 1)

    # ---- caregiver view (the whole page scrolls)
    def _build_caregiver(self, host):
        host.rowconfigure(0, weight=1)
        host.columnconfigure(0, weight=1)
        self.cg_scroll = ScrollFrame(host, C["page"])
        self.cg_scroll.grid(row=0, column=0, sticky="nsew")
        g = self.cg_scroll.inner
        g.columnconfigure(0, weight=1, uniform="cg")
        g.columnconfigure(1, weight=1, uniform="cg")

        head = tk.Frame(g, bg=C["page"])
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(4, 8), padx=(0, 6))
        tk.Label(head, text="PATIENT", font=(F, 8, "bold"), fg=C["muted"], bg=C["page"]).pack(anchor="w")
        tk.Label(head, text="Support at a glance", font=(F, 18, "bold"), fg=C["ink"], bg=C["page"]).pack(anchor="w")

        # 01 messages from the patient: latest on top, newest first, scrollable
        inbox = mk_panel(g)
        inbox.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12), padx=(0, 6))
        self.inbox_panel = inbox
        title_row(inbox, "01", "Messages from the patient", "NEWEST FIRST", C["orange"])
        self.req_lbl = tk.Label(inbox, text="No requests yet", font=(F, 24, "bold"), fg=C["muted"], bg=C["paper"],
                                anchor="w", justify="left", wraplength=1000)
        self.req_lbl.pack(fill="x")
        self.req_time = tk.Label(inbox, text="", font=(F, 10), fg=C["muted"], bg=C["paper"], anchor="w")
        self.req_time.pack(fill="x", pady=(2, 8))
        inbox.bind("<Configure>", lambda e: self.req_lbl.configure(wraplength=max(300, e.width - 40)))
        wrap = tk.Frame(inbox, bg=C["paper"])
        wrap.pack(fill="x")
        sb = ttk.Scrollbar(wrap, orient="vertical")
        self.inbox = tk.Text(wrap, height=9, font=(F, 11), bg="#f7f8f9", relief="flat", wrap="word",
                             state="disabled", yscrollcommand=sb.set, padx=8, pady=6)
        sb.config(command=self.inbox.yview)
        sb.pack(side="right", fill="y")
        self.inbox.pack(side="left", fill="x", expand=True)
        self.inbox.tag_configure("urgent", background=C["danger_soft"], foreground=C["danger"],
                                 font=(F, 11, "bold"))
        self.inbox.tag_configure("unread", background=C["orange_soft"], font=(F, 11, "bold"))
        self.inbox.tag_configure("read", foreground=C["muted"])
        ibtn = tk.Frame(inbox, bg=C["paper"])
        ibtn.pack(fill="x", pady=(8, 0))
        mk_button(ibtn, "Mark all as read", self.mark_read, "primary").pack(side="left")
        mk_button(ibtn, "Acknowledge SOS", self.mark_read, "danger").pack(side="left", padx=6)
        mk_button(ibtn, "Clear list", self.clear_messages).pack(side="left")

        status = mk_panel(g)
        status.grid(row=2, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        title_row(status, "02", "Patient status", "LIVE")
        self.cg = {}
        for key, cap in (("camera", "Camera"), ("face", "Face detection"), ("position", "Patient position"),
                         ("tracking", "Eye tracking"), ("calibration", "Eye calibration"), ("mode", "Gaze mode"),
                         ("voice", "Voice output"), ("hardware", "Hardware"), ("light", "Room light"),
                         ("fan", "Fan"), ("message", "Last spoken")):
            self.cg[key] = check_row(status, cap)

        ctl = mk_panel(g)
        ctl.grid(row=2, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
        title_row(ctl, "03", "Controls", "CAREGIVER")
        tk.Label(ctl, text="Eye calibration runs on this window: the patient looks at the red dots.",
                 font=(F, 9), fg=C["muted"], bg=C["paper"], wraplength=420, justify="left").pack(anchor="w")
        r1 = tk.Frame(ctl, bg=C["paper"])
        r1.pack(fill="x", pady=(4, 10))
        mk_button(r1, "Calibrate eyes", self.start_eye_cal, "primary").pack(side="left")
        mk_button(r1, "Gaze mode", self.toggle_mode).pack(side="left", padx=6)
        mk_button(r1, "Re-centre (Z)", self.start_recenter).pack(side="left", padx=6)
        mk_button(r1, "Reset calibration", self.reset_cal).pack(side="left")
        r1b = tk.Frame(ctl, bg=C["paper"])
        r1b.pack(fill="x", pady=(0, 10))
        self.sel_btn2 = mk_button(r1b, "Select by: Slow blink", self.toggle_select)
        self.sel_btn2.pack(side="left", anchor="s")
        self.hold_scale = tk.Scale(r1b, from_=HOLD_RANGE[0], to=HOLD_RANGE[1], resolution=0.05, orient="horizontal",
                                   length=230, label="Slow-blink time (s): keep the eyes closed this long",
                                   command=self.on_hold_scale, bg=C["paper"], highlightthickness=0, font=(F, 8))
        self.hold_scale.set(HOLD_DEFAULT)
        self.hold_scale.pack(side="left", padx=10)
        r2 = tk.Frame(ctl, bg=C["paper"])
        r2.pack(fill="x", pady=(0, 10))
        self.btn_light = mk_button(r2, "Room light: OFF", lambda: self.toggle_device("light"))
        self.btn_light.pack(side="left")
        self.btn_fan = mk_button(r2, "Fan: OFF", lambda: self.toggle_device("fan"))
        self.btn_fan.pack(side="left", padx=6)
        r3 = tk.Frame(ctl, bg=C["paper"])
        r3.pack(fill="x", pady=(0, 6))
        self.speak_var = tk.StringVar()
        entry = ttk.Entry(r3, textvariable=self.speak_var, width=28)
        entry.pack(side="left", fill="x", expand=True, ipady=3)
        entry.bind("<Return>", lambda _e: self.speak_custom())
        mk_button(r3, "Speak to patient", self.speak_custom).pack(side="left", padx=(6, 0))
        mk_button(ctl, "Test voice", lambda: self.backend.say("Voice output is working.")).pack(anchor="w")

        hist = mk_panel(g)
        hist.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(0, 12), padx=(0, 6))
        title_row(hist, "04", "Activity log", "LATEST FIRST")
        wrap = tk.Frame(hist, bg=C["paper"])
        wrap.pack(fill="both", expand=True)
        sb2 = ttk.Scrollbar(wrap, orient="vertical")
        self.log_text = tk.Text(wrap, height=10, font=(F, 10), bg="#f7f8f9", relief="flat", wrap="word",
                                state="disabled", yscrollcommand=sb2.set, padx=8, pady=6)
        sb2.config(command=self.log_text.yview)
        sb2.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.tag_configure("crit", background=C["danger_soft"], foreground=C["danger"])
        self.log_text.tag_configure("info", foreground=C["ink"])

    # ---- messages patient -> caregiver
    def add_message(self, text, urgent=False, via="eyes"):
        m = dict(ts=time.time(), text=text, urgent=urgent, read=False, via=via)
        self.messages.append(m)
        del self.messages[:-300]
        self.backend.log_event("message", "Patient: %s" % text, "critical" if urgent else "info")
        self.render_inbox()
        self.update_alert()
        self.paint_rolebar()
        if self.role == "caregiver":
            self.cg_scroll.to_top()                     # new message -> show it at the top of the page
        if winsound:
            try:
                winsound.MessageBeep(winsound.MB_ICONHAND if urgent else winsound.MB_ICONASTERISK)
            except Exception:  # noqa: BLE001
                pass

    def render_inbox(self):
        t = self.inbox
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not self.messages:
            t.insert("end", "No messages yet.")
            self.req_lbl.configure(text="No requests yet", fg=C["muted"])
            self.req_time.configure(text="")
        for m in reversed(self.messages):               # newest first
            tag = "urgent" if m["urgent"] else ("unread" if not m["read"] else "read")
            t.insert("end", "%s   %s%s\n" % (time.strftime("%H:%M:%S", time.localtime(m["ts"])), m["text"],
                                             "" if m["read"] else "   \u25cf NEW"), tag)
        t.configure(state="disabled")
        t.yview_moveto(0)
        if self.messages:
            last = self.messages[-1]
            self.req_lbl.configure(text=last["text"], fg=C["danger"] if last["urgent"] else C["ink"])
            self.req_time.configure(text="Requested at %s" % time.strftime("%H:%M:%S", time.localtime(last["ts"])))

    def update_alert(self):
        unread = [m for m in self.messages if not m["read"]]
        urgent = [m for m in unread if m["urgent"]]
        show = bool(urgent or (unread and self.role == "caregiver"))
        last = (urgent or unread or [None])[-1]
        key = (show, last["ts"] if last else None, len(unread))
        if key == self.alert_key:
            return
        self.alert_key = key
        if not show:
            self.alert.pack_forget()
            return
        crit = bool(urgent)
        bg = C["danger_soft"] if crit else C["warning_soft"]
        self.alert.configure(bg=bg)
        self.alert_lbl.configure(bg=bg, fg=C["danger"] if crit else C["warning"],
                                 text="%s  %s   -   %s%s" % ("EMERGENCY" if crit else "New message",
                                                             time.strftime("%H:%M:%S", time.localtime(last["ts"])),
                                                             last["text"],
                                                             "   (+%d more)" % (len(unread) - 1) if len(unread) > 1 else ""))
        self.alert.pack(fill="x", padx=14, pady=(0, 8), before=self.nb)

    def mark_read(self):
        for m in self.messages:
            m["read"] = True
        self.backend.ack_sos()
        self.backend.log_event("ack", "Caregiver marked messages as read")
        self.render_inbox()
        self.update_alert()
        self.paint_rolebar()

    def clear_messages(self):
        self.messages.clear()
        self.render_inbox()
        self.update_alert()
        self.paint_rolebar()

    # ---- patient actions
    def activate(self, i, via="eyes"):
        """Run menu option i: speak it, tell the caregiver, switch the room device if it is one."""
        if i >= len(self.options):
            return
        o = self.options[i]
        text = o["label"]
        if o.get("device"):
            dev = o["device"]
            on = self.backend.state(dev) != "on"
            self.backend.device(dev, on)
            text = "%s %s" % (o["label"], "ON" if on else "OFF")
        self.backend.say(text)
        self.spoken_text = text
        self.flash = (("tile", i), time.time() + 0.7)
        self.paint_tile(i)
        self.add_message(text, bool(o.get("urgent")), via)
        if self.eye:
            self.eye.note("SELECT %s" % text)

    def sos(self):
        self.backend.say("I need help now. Please come.")
        self.backend.sos()
        self.spoken_text = "I need help now. Please come."
        self.add_message("EMERGENCY - patient pressed the help button", True, "button")

    # ---- caregiver actions
    def toggle_device(self, dev):
        on = self.backend.state(dev) != "on"
        self.backend.device(dev, on)
        self.backend.log_event("device", "Caregiver set %s %s" % (dev, "ON" if on else "OFF"))

    def speak_custom(self):
        text = self.speak_var.get().strip()
        if text:
            self.backend.say(text)
            self.backend.log_event("speak", "Caregiver said: %s" % text)
            self.note = ("Caregiver: %s" % text, time.time() + 8)
            self.speak_var.set("")

    # ---- eye control
    def start_eye_cal(self):
        if self.eye is None or self.landing_visible:
            return
        s = self.eye.snapshot()
        if s["error"]:
            messagebox.showerror("Eye tracking", s["error"])
        elif s["cal"]["active"]:
            self.eye.cancel_calibration()
        else:
            self.target_hist.clear()
            self.eye.start_calibration(EYE_CAL_POINTS)

    def start_recenter(self):
        """Quick drift fix: look at the middle dot for ~3 s; the calibration itself is kept."""
        if self.eye is None or self.landing_visible:
            return
        s = self.eye.snapshot()
        if not s["calibrated"]:
            self.note = ("Calibrate first (E)", time.time() + 3)
        elif not s["cal"]["active"]:
            self.target_hist.clear()
            self.eye.start_calibration([(0.5, 0.5)], prep=1.0, hold=1.3, recenter=True)

    def toggle_select(self):
        if self.eye is None:
            return
        mode = "double" if self.snap["select_mode"] == "slow" else "slow"
        self.eye.set_select(mode=mode)
        self.snap["select_mode"] = mode
        self.backend.log_event("eye", "Select by: %s" % ("double blink" if mode == "double" else "slow blink"))

    def on_hold_scale(self, value):
        if self.eye is not None:
            self.eye.set_select(hold=float(value))
            self.snap["hold"] = float(value)

    def nudge_hold(self, delta):
        v = min(max(round(self.snap["hold"] + delta, 2), HOLD_RANGE[0]), HOLD_RANGE[1])
        self.hold_scale.set(v)
        self.note = ("Slow-blink time: %.2f s" % v, time.time() + 2)

    def select_phrase(self):
        s = self.snap
        if s["select_mode"] == "double":
            return "close your eyes twice quickly"
        return "close your eyes slowly (%.1f s)" % s["hold"]

    def debounce(self, cand):
        """Pointer mode: the highlight only jumps once the gaze has stayed on the new option for TARGET_DWELL."""
        now = time.monotonic()
        if cand == self.eye_target:
            self.cand = None
            return cand
        if cand != self.cand:
            self.cand, self.cand_t = cand, now
        if now - self.cand_t >= TARGET_DWELL:
            self.cand = None
            return cand
        return self.eye_target

    def reset_cal(self):
        if self.eye and messagebox.askyesno("Reset", "Delete the saved eye calibration?"):
            self.eye.reset_calibration()

    def toggle_mode(self):
        self.mode = "step" if self.mode == "pointer" else "pointer"
        self.step_next = 0.0
        self.mode_btn.configure(text="Mode: %s (M)" % ("Step" if self.mode == "step" else "Pointer"))
        self.backend.log_event("eye", "Gaze mode: %s" % self.mode)

    def _rect(self, w):
        x0 = w.winfo_rootx() - self.root.winfo_rootx()
        y0 = w.winfo_rooty() - self.root.winfo_rooty()
        return x0, y0, x0 + w.winfo_width(), y0 + w.winfo_height()

    def _target_rects(self):
        items = [(("role", r), self._rect(lb)) for r, lb in self.seg.items()]
        if self.role == "patient":
            items += [(("tile", i), self._rect(t[0])) for i, t in enumerate(self.tiles)]
            items.append((("sos", None), self._rect(self.sos_btn)))
        return items

    def hit_test(self, px, py, margin=28):
        """Option under the gaze point; stays on the current one while the gaze is in the gaps between."""
        items = self._target_rects()
        for key, (x0, y0, x1, y1) in items:
            if x0 <= px <= x1 and y0 <= py <= y1:
                return key
        for key, (x0, y0, x1, y1) in items:
            if key == self.eye_target and x0 - margin <= px <= x1 + margin and y0 - margin <= py <= y1 + margin:
                return key
        return None

    def step_move(self, dx, dy):
        """Step mode: next highlighted option after a look LEFT/RIGHT (dx) or UP/DOWN (dy)."""
        n = len(self.options)
        rows = (n + 2) // 3
        t = self.eye_target
        if self.role != "patient":
            cur = t[1] if t and t[0] == "role" else self.role
            return ("role", ROLES[min(max(ROLES.index(cur) + dx, 0), 1)])
        if t is None:
            return ("tile", 0)
        kind, val = t
        if kind == "role":
            i = min(max(ROLES.index(val) + dx, 0), 1)
            return ("tile", 0 if i == 0 else min(2, n - 1)) if dy > 0 else ("role", ROLES[i])
        if kind == "sos":
            return ("tile", min((rows - 1) * 3 + 1, n - 1)) if dy < 0 else t
        r, c = divmod(val, 3)
        r, c = r + dy, c + dx
        if r < 0:
            return ("role", "patient" if c <= 1 else "caregiver")
        if r >= rows:
            return ("sos", None)
        return ("tile", min(r * 3 + min(max(c, 0), 2), n - 1))

    def target_label(self, target):
        if target is None:
            return ""
        kind, val = target
        if kind == "role":
            return "%s view" % ROLE_TEXT[val]
        if kind == "sos":
            return "I NEED HELP NOW"
        return self.options[val]["label"] if val < len(self.options) else ""

    def set_eye_target(self, target):
        if target == self.eye_target:
            return
        old, self.eye_target = self.eye_target, target
        for t in (old, target):
            if t and t[0] == "tile" and t[1] < len(self.tiles):
                self.paint_tile(t[1])
        if ("sos", None) in (old, target):
            self.paint_sos()
        self.paint_rolebar()
        if self.eye:
            self.eye.set_hover_label(self.target_label(target))

    def activate_target(self, target, via="eyes"):
        if target is None:
            self.note = ("Nothing selected - look at an option, then %s" % self.select_phrase(), time.time() + 3)
            return
        kind, val = target
        if kind == "role":
            self.set_role(val)
            self.note = ("Switched to %s view" % ROLE_TEXT[val], time.time() + 3)
            if self.eye:
                self.eye.note("SELECT %s view" % ROLE_TEXT[val])
        elif kind == "sos":
            self.sos()
        else:
            self.activate(val, via)

    def handle_select(self, ev):
        """Slow / double blink: pick what the eyes were on just BEFORE the eyes started closing (gaze drifts)."""
        t0, target = ev["t_first"] - 0.15, self.eye_target
        for ts, tg in reversed(self.target_hist):
            if ts <= t0:
                target = tg
                break
        self.activate_target(target, "eyes")

    def eye_status(self, s):
        if self.eye is None:
            return "Off (arrows + Enter)", C["muted"]
        if s["error"]:
            return "Error", C["danger"]
        if not s["ready"]:
            return "Loading model...", C["muted"]
        if time.monotonic() - s["last_frame"] > 2.0:
            return "No camera frames", C["danger"]
        if not s["face"]:
            return "No face", C["warning"]
        if not s["calibrated"]:
            return "Needs calibration", C["warning"]
        return "Ready", C["success"]

    def position_status(self, s):
        if not s["face"]:
            return "Waiting", C["warning"]
        if s["bright"] < 55:
            return "Too dark", C["warning"]
        if s["face_w"] < 0.16:
            return "Move closer", C["warning"]
        if s["face_w"] > 0.75:
            return "Move back", C["warning"]
        return "Good", C["success"]

    def show_eye_dot(self, spot):
        if spot is None:
            self.edot.place_forget()
            return
        x, y, kind = spot
        if kind != self.edot_kind:
            self.edot_kind = kind
            size, fill = (36, C["danger"]) if kind == "target" else (22, C["orange"])
            self.edot.configure(width=size, height=size)
            self.edot.coords(self.edot_oval, 2, 2, size - 2, size - 2)
            self.edot.itemconfigure(self.edot_oval, fill=fill)
        self.edot.place(x=int(x), y=int(y), anchor="center")
        self.edot.lift()

    def tick_eye(self):
        try:
            self.eye_step()
        except Exception:  # noqa: BLE001
            log.exception("eye tick failed")
        finally:
            self.root.after(33, self.tick_eye)

    def eye_step(self):
        if self.eye is None or self.landing_visible:
            self.show_eye_dot(None)
            self.show_cal_label(None)
            return
        s = self.snap = self.eye.snapshot()
        self.update_blink_ui(s)
        cal = s["cal"]
        RW, RH = self.root.winfo_width(), self.root.winfo_height()
        events = self.eye.pop_events()
        spot, msg, colour = None, "", C["muted"]
        use = self.eye_var.get()
        if s["error"]:
            msg, colour = "Eye tracking unavailable: %s" % s["error"], C["danger"]
        elif not s["ready"]:
            msg = "Eye tracking: loading the face model (first start downloads it)..."
        elif cal["active"] and cal["target"]:
            spot = (cal["target"][0] * RW, cal["target"][1] * RH, "target")
            self.show_cal_label(("Re-centring: look at the red dot\n%s" % cal["message"]) if cal["recenter"] else
                                "Eye calibration %d/%d\n%s" % (cal["index"], cal["total"], cal["message"]))
            msg, colour = "Calibrating - keep your head still and follow the red dot (Esc cancels)", C["danger"]
        elif not s["calibrated"]:
            msg, colour = "Eye tracking needs calibration: press E or click 'Calibrate eyes'", C["warning"]
        elif not use:
            msg = "Eye control is off"
        elif not s["face"]:
            msg, colour = "Face not detected - move into the camera view", C["warning"]
        elif s["pointer"] is not None:
            px, py = s["pointer"][0] * RW, s["pointer"][1] * RH
            spot = (px, py, "pointer")
            if self.mode == "pointer":
                self.set_eye_target(self.debounce(self.hit_test(px, py)))
            else:
                self.step_from_gaze(s["pointer"])
            label = self.target_label(self.eye_target)
            if self.mode == "pointer":
                msg = ("Looking at: %s  -  %s to select" % (label, self.select_phrase())) if label else \
                      "Look at an option, then %s to select it" % self.select_phrase()
            else:
                msg = "Step mode: look LEFT / RIGHT / UP / DOWN to move, %s to select (on: %s)" % (
                    self.select_phrase(), label)
            colour = C["orange"]
        if not cal["active"]:
            self.show_cal_label(None)
        if not msg and s["cal_message"]:
            msg = s["cal_message"]
        if s["cal_message"] and s["cal_message"] != self.cal_msg_seen:
            self.cal_msg_seen = s["cal_message"]
            self.backend.log_event("eye", s["cal_message"])
            if not cal["active"]:
                self.note = (s["cal_message"], time.time() + 6)
        self.show_eye_dot(spot if use or cal["active"] else None)
        self.eye_hint.configure(text=msg, fg=colour)
        if use and s["calibrated"] and not cal["active"]:
            self.target_hist.append((time.monotonic(), self.eye_target))
            for ev in events:
                self.handle_select(ev)

    def update_blink_ui(self, s):
        """Live blink meter. In slow-blink mode the bar fills while the eyes are held closed (full = select)."""
        if s["closed"] and s["select_mode"] == "slow":
            self.blink_bar["value"] = min(100.0, 100.0 * s["close_dur"] / max(s["hold"], 0.1))
            self.blink_txt.configure(text="CLOSED %.1f / %.1f s" % (s["close_dur"], s["hold"]), fg=C["orange"])
        else:
            self.blink_bar["value"] = min(100.0, s["blink"] * 100)
            txt = "CLOSED" if s["closed"] else "open"
            if s["last_blink"]:
                txt += "    last close %.2f s" % s["last_blink"]
            self.blink_txt.configure(text=txt, fg=C["orange"] if s["closed"] else C["ink"])

    def step_from_gaze(self, pointer):
        u, v = pointer
        dx = (u > 0.70) - (u < 0.30)
        dy = (v > 0.75) - (v < 0.25)
        now = time.monotonic()
        if dx or dy:
            if now >= self.step_next:
                self.set_eye_target(self.step_move(dx, dy))
                self.step_next = now + STEP_REPEAT
        else:
            self.step_next = now + STEP_FIRST          # looking at the centre: re-arm

    def show_cal_label(self, text):
        if text is None:
            if self.cal_label_on:
                self.cal_label.place_forget()
                self.cal_label_on = False
            return
        self.cal_label.configure(text=text)
        if not self.cal_label_on:
            self.cal_label.place(relx=0.5, rely=0.27, anchor="center")
            self.cal_label_on = True
        self.cal_label.lift()

    # ---- keyboard / wheel
    def on_key(self, e):
        if self.landing_visible:
            return
        try:
            if isinstance(self.root.focus_get(), (tk.Entry, ttk.Entry)):
                return
        except KeyError:
            pass
        k = e.keysym.lower()
        if k == "e":
            self.start_eye_cal()
        elif k == "m":
            self.toggle_mode()
        elif k == "b":
            self.toggle_select()
        elif k == "z":
            self.start_recenter()
        elif k == "bracketleft":
            self.nudge_hold(-0.1)
        elif k == "bracketright":
            self.nudge_hold(0.1)
        elif k == "f11":
            self.fullscreen = not self.fullscreen
            self.root.attributes("-fullscreen", self.fullscreen)
        elif k == "escape":
            if self.eye and self.snap["cal"]["active"]:
                self.eye.cancel_calibration()
            elif self.fullscreen:
                self.fullscreen = False
                self.root.attributes("-fullscreen", False)
        elif k in ("return", "space", "kp_enter"):
            self.activate_target(self.eye_target, "keyboard")
        elif k in ("left", "right", "up", "down"):
            if self.role == "caregiver" and k in ("up", "down"):
                self.cg_scroll.scroll(-3 if k == "up" else 3)
            else:
                self.set_eye_target(self.step_move({"left": -1, "right": 1}.get(k, 0), {"up": -1, "down": 1}.get(k, 0)))
        elif k in ("prior", "next") and self.role == "caregiver":
            self.cg_scroll.scroll(-10 if k == "prior" else 10)

    def on_wheel(self, e):
        """Mouse wheel scrolls the caregiver page (unless the pointer is over a text box that scrolls itself)."""
        if self.role != "caregiver":
            return
        w = self.root.winfo_containing(e.x_root, e.y_root)
        while w is not None:
            if isinstance(w, tk.Text):
                return
            if w is self.cg_scroll:
                break
            w = w.master
        else:
            return
        if getattr(e, "num", None) == 4:
            units = -3
        elif getattr(e, "num", None) == 5:
            units = 3
        else:
            units = -int(e.delta / 120) * 3 if abs(e.delta) >= 120 else (-3 if e.delta > 0 else 3)
        self.cg_scroll.scroll(units)

    # ---- timers
    def tick_video(self):
        try:
            if self.eye is None:
                self.cam.configure(text="Eye tracking is off (--no-eye).\nUse the arrow keys + Enter, or click.")
            else:
                n = self.eye.preview_n
                if n != self.preview_n and self.eye.preview is not None:
                    self.preview_n = n
                    img = ImageOps.fit(Image.fromarray(self.eye.preview), (CAM_W, CAM_H), method=RESAMPLE)
                    self.photo = ImageTk.PhotoImage(img)
                    self.cam.configure(image=self.photo, text="")
                elif self.photo is None:
                    s = self.snap
                    self.cam.configure(text=("Camera / model problem:\n" + s["error"]) if s["error"]
                                       else "Starting camera and loading the face model...")
        except Exception:  # noqa: BLE001
            log.exception("video tick failed")
        finally:
            self.root.after(40, self.tick_video)

    def tick_ui(self):
        try:
            self.render()
        except Exception:  # noqa: BLE001
            log.exception("render failed")
        finally:
            self.root.after(200, self.tick_ui)

    def render(self):
        s = self.snap
        est, ecol = self.eye_status(s)
        pos, pcol = self.position_status(s)
        self.sys_lbl.configure(text="\u25cf Eye tracking: %s" % est, fg=ecol)
        if self.flash[0] and time.time() > self.flash[1]:
            kind, i = self.flash[0]
            self.flash = (None, 0.0)
            self.paint_tile(i)
        self.paint_rolebar()
        self.update_alert()

        # patient view
        look = self.target_label(self.eye_target)
        self.look_lbl.configure(text=look or "-")
        note, until = self.note
        self.spoken.configure(text=note if time.time() < until else self.spoken_text)
        self.dev_light.configure(text="ON" if self.backend.state("light") == "on" else "OFF")
        self.dev_fan.configure(text="ON" if self.backend.state("fan") == "on" else "OFF")
        self.st_face.configure(text="Detected" if s["face"] else "Not detected",
                               fg=C["success"] if s["face"] else C["warning"])
        self.st_pos.configure(text=pos, fg=pcol)
        self.st_track.configure(text=est, fg=ecol)
        self.update_blink_ui(s)
        slow = s["select_mode"] == "slow"
        self.sel_btn.configure(text="Select: %s (B)" % ("Slow blink" if slow else "Double blink"))
        self.sel_btn2.configure(text="Select by: %s" % ("Slow blink" if slow else "Double blink"))
        self.sub_lbl.configure(text="Look at an option (orange), then %s to select it." % self.select_phrase())
        fs = s["frame_size"]
        self.fps_lbl.configure(text="camera %s   %.0f fps%s" % (("%dx%d" % fs) if fs else "-", s["fps"],
                                                                "" if s["bright"] >= 55 else "   (too dark)"))

        # caregiver view
        if self.role != "caregiver":
            return
        cg = self.cg
        cam_ok = self.eye is not None and time.monotonic() - s["last_frame"] < 2.0
        cg["camera"].configure(text="Ready" if cam_ok else ("Off" if self.eye is None else "No frames"),
                               fg=C["success"] if cam_ok else C["danger"])
        cg["face"].configure(text="Detected" if s["face"] else "Not detected")
        cg["position"].configure(text=pos, fg=pcol)
        cg["tracking"].configure(text=est, fg=ecol)
        cg["calibration"].configure(text="In progress" if s["cal"]["active"] else
                                    (("Ready (typical error %.0f%% of the window)" % (s["accuracy"] * 100))
                                     if s["calibrated"] and s["accuracy"] is not None else
                                     ("Ready" if s["calibrated"] else "Required")))
        cg["mode"].configure(text="Step (look left/right/up/down)" if self.mode == "step" else "Pointer (look at it)")
        cg["voice"].configure(text="Ready" if self.backend.voice_ok else "Unavailable (pip install pyttsx3)")
        cg["hardware"].configure(text=self.backend.hardware)
        light, fan = self.backend.state("light") == "on", self.backend.state("fan") == "on"
        cg["light"].configure(text="ON" if light else "OFF")
        cg["fan"].configure(text="ON" if fan else "OFF")
        cg["message"].configure(text=self.spoken_text)
        self.btn_light.configure(text="Room light: %s" % ("ON" if light else "OFF"))
        self.btn_fan.configure(text="Fan: %s" % ("ON" if fan else "OFF"))

        evs = list(self.backend.events)[:100]
        key = (len(evs), evs[0] if evs else None)
        if key == self.log_key:
            return
        self.log_key = key
        t = self.log_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not evs:
            t.insert("end", "No activity recorded yet.")
        for ts, lvl, text in evs:
            t.insert("end", "%s   %s\n" % (time.strftime("%H:%M:%S", time.localtime(ts)), text),
                     "crit" if lvl in ("critical", "danger") else "info")
        t.configure(state="disabled")


# ----------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="AAC eye-tracking desktop app (single file)")
    ap.add_argument("--camera", type=int, default=int(os.environ.get("ET_CAMERA", 0)), help="camera index")
    ap.add_argument("--width", type=int, default=1280, help="camera width (default 1280; HD gives better eye tracking)")
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--list-cameras", action="store_true", help="show which camera indexes work, then exit")
    ap.add_argument("--no-eye", action="store_true", help="no camera: arrow keys + Enter / mouse clicks only")
    ap.add_argument("--record", nargs="?", const="eye_log.csv", default=None, metavar="FILE",
                    help="record eye movement, hovered option and selections to a CSV file")
    ap.add_argument("--core", action="store_true", help="use aac_system.py for voice and ESP32 room devices")
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--fullscreen", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.list_cameras:
        list_cameras()
        return
    try:                                   # crisp text on high-DPI Windows screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    try:
        backend = Backend(use_core=args.core, tts=not args.no_tts)
    except ImportError:
        sys.exit("--core needs aac_system.py in the same folder")
    eye = None
    if not args.no_eye:
        eye = EyeTracker(args.camera, record_path=args.record, width=args.width, height=args.height)
        if eye.load_calibration():
            log.info("loaded the saved eye calibration (press E to redo it)")
        eye.start()
    root = tk.Tk()
    App(root, backend, eye, args)
    root.mainloop()
    if eye:
        eye.shutdown()


if __name__ == "__main__":
    main()