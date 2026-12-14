import os
import time
import json
import threading
from flask import Flask, render_template, Response, jsonify, request, session, redirect, url_for
import cv2

from vision.gaze_tracker import gaze_tracker
from services.database import db_service
from services.esp32_bridge import esp32_bridge

app = Flask(__name__)
app.secret_key = 'aac_system_secret_key_2026'

class SharedCamera:
    """Thread-safe background camera frame capturer with multi-index fallback."""
    def __init__(self):
        self.cap = None
        self.running = True
        self.frame = None
        self.lock = threading.Lock()
        self._init_camera()
        self.thread = threading.Thread(target=self._update, daemon=True)
        self.thread.start()

    def _init_camera(self):
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None
            
        # Try Index 0 default, then CAP_DSHOW + 0, then Index 1
        for src in [0, cv2.CAP_DSHOW + 0, 1, cv2.CAP_DSHOW + 1]:
            try:
                cap = cv2.VideoCapture(src)
                if cap.isOpened():
                    ret, test_frame = cap.read()
                    if ret and test_frame is not None:
                        self.cap = cap
                        print(f"[CAMERA] [SharedCamera] Webcam opened successfully on source index {src}")
                        return
                cap.release()
            except Exception:
                pass
        print("[WARNING] [SharedCamera] Physical webcam currently locked/busy. Running synthetic camera feed mode.")

    def _generate_synthetic_frame(self):
        """Generates bright synthetic video frame if webcam device is locked or unavailable."""
        img = np.zeros((480, 640, 3), dtype=np.uint8)
        img[:] = (45, 35, 25) # Bright studio background
        # Grid frame
        cv2.rectangle(img, (20, 20), (620, 460), (70, 50, 40), 2)
        # Face Contour
        cv2.ellipse(img, (320, 230), (110, 150), 0, 0, 360, (220, 220, 220), 3)
        # Interactive Eyes & Iris
        t = time.time()
        dx = int(np.sin(t * 2.5) * 25)
        dy = int(np.cos(t * 2.5) * 12)
        # Left Eye
        cv2.ellipse(img, (260, 210), (30, 16), 0, 0, 360, (255, 255, 255), -1)
        cv2.circle(img, (260 + dx, 210 + dy), 9, (255, 120, 0), -1)
        cv2.circle(img, (260 + dx, 210 + dy), 4, (0, 255, 0), -1)
        # Right Eye
        cv2.ellipse(img, (380, 210), (30, 16), 0, 0, 360, (255, 255, 255), -1)
        cv2.circle(img, (380 + dx, 210 + dy), 9, (255, 120, 0), -1)
        cv2.circle(img, (380 + dx, 210 + dy), 4, (0, 255, 0), -1)
        
        cv2.putText(img, "LIVE IRIS VISION FEED (SIMULATED)", (110, 410), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        return img

    def _update(self):
        failed_reads = 0
        last_reconnect_attempt = time.time()

        while self.running:
            if self.cap and self.cap.isOpened():
                ret, frame = self.cap.read()
                if ret and frame is not None:
                    failed_reads = 0
                    with self.lock:
                        self.frame = frame
                else:
                    failed_reads += 1
                    time.sleep(0.02)
                    if failed_reads > 25:
                        print("[CAMERA] consecutive frame read errors, re-initializing camera...")
                        self._init_camera()
                        failed_reads = 0
            else:
                synth = self._generate_synthetic_frame()
                with self.lock:
                    self.frame = synth
                time.sleep(0.05)
                # Attempt to lock onto physical camera every 3 seconds
                if time.time() - last_reconnect_attempt > 3.0:
                    last_reconnect_attempt = time.time()
                    self._init_camera()

    def get_frame(self):
        with self.lock:
            return self.frame.copy() if self.frame is not None else None

camera = SharedCamera()

# Live Video Stream Generator (MJPEG)
def gen_frames():
    while True:
        frame = camera.get_frame()
        if frame is None:
            time.sleep(0.03)
            continue
        
        _, _, _, _, annotated = gaze_tracker.process_frame(frame)
        ret, buffer = cv2.imencode('.jpg', annotated)
        frame_bytes = buffer.tobytes()

        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        time.sleep(0.03)

# Real-Time Gaze Coordinates Event Stream (SSE)
def gen_gaze_events():
    while True:
        frame = camera.get_frame()
        if frame is not None:
            calib_x, calib_y, raw_x, raw_y, _ = gaze_tracker.process_frame(frame)
            data = json.dumps({
                "x": calib_x,
                "y": calib_y,
                "raw_x": raw_x,
                "raw_y": raw_y
            })
            yield f"data: {data}\n\n"
        time.sleep(0.03)  # ~30 FPS

# --- Global Context Processor for Jinja Templates ---
@app.context_processor
def inject_global_variables():
    prof = db_service.get_profile() or {"name": "Patient", "age": 42}
    return dict(profile=prof)

# --- Page Routes ---

@app.route('/')
def index():
    profile = db_service.get_profile()
    return render_template('index.html', profile=profile)

@app.route('/caregiver')
def caregiver():
    if 'cg_user' not in session:
        return redirect(url_for('caregiver_login'))
    profile = db_service.get_profile()
    cg_name = session.get('cg_name', 'Caregiver')
    return render_template('caregiver.html', profile=profile, caregiver_name=cg_name)

@app.route('/caregiver/login', methods=['GET', 'POST'])
def caregiver_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        cg = db_service.authenticate_caregiver(username, password)
        if cg:
            session['cg_user'] = cg['username']
            session['cg_name'] = cg['name']
            return redirect(url_for('caregiver'))
        return render_template('caregiver_login.html', error="Invalid username or password.")
    return render_template('caregiver_login.html')

@app.route('/caregiver/register', methods=['POST'])
def caregiver_register():
    name = request.form.get('name')
    username = request.form.get('username')
    password = request.form.get('password')
    patient_name = request.form.get('patient_name')
    patient_age = request.form.get('patient_age', 42)

    cg, err = db_service.register_caregiver(username, password, name, patient_name, patient_age)
    if err:
        return render_template('caregiver_login.html', error=err)
    
    session['cg_user'] = cg['username']
    session['cg_name'] = cg['name']
    return redirect(url_for('caregiver'))

@app.route('/caregiver/logout', methods=['GET', 'POST'])
def caregiver_logout():
    session.clear()
    return redirect(url_for('caregiver_login'))

@app.route('/video_feed')
def video_feed():
    return Response(gen_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/stream/gaze')
def stream_gaze():
    return Response(gen_gaze_events(), mimetype='text/event-stream')

# --- API Endpoints ---

@app.route('/api/profile', methods=['GET', 'POST'])
def api_profile():
    if request.method == 'POST':
        data = request.get_json()
        updated = db_service.update_profile(data)
        return jsonify({"status": "SUCCESS", "profile": updated})
    return jsonify(db_service.get_profile())

@app.route('/api/calibrate', methods=['GET', 'POST'])
def api_calibrate():
    if request.method == 'POST':
        data = request.get_json()
        points = data.get("points", {})
        result = db_service.save_calibration(points)
        return jsonify({"status": "SUCCESS", "calibration": result})
    return jsonify(db_service.get_calibration())

@app.route('/api/command', methods=['POST'])
def api_command():
    data = request.get_json()
    cmd_type = data.get('type')  # COMMUNICATION, DAILY_NEEDS, HEALTH, EMERGENCY, SMART_HOME
    cmd_text = data.get('text')  # e.g., "I need water"
    action_code = data.get('action') # e.g., "LIGHT_TOGGLE", "SOS_ALERT"

    db_service.add_log(cmd_type, f"AAC Selection: {cmd_text}", action_code or cmd_type)

    # Smart Home Relay Handling
    if cmd_type == 'SMART_HOME':
        devices = db_service.get_devices()
        if action_code == 'LIGHT_TOGGLE':
            db_service.update_device('light', not devices.get('light'))
        elif action_code == 'FAN_TOGGLE':
            db_service.update_device('fan', not devices.get('fan'))
        elif action_code == 'BUZZER_TOGGLE':
            db_service.update_device('buzzer', not devices.get('buzzer'))

    # Emergency SOS Handling
    elif cmd_type == 'EMERGENCY' or action_code == 'SOS_ALERT':
        db_service.trigger_sos()

    return jsonify({
        "status": "SUCCESS",
        "type": cmd_type,
        "text": cmd_text,
        "devices": db_service.get_devices(),
        "emergency": db_service.get_emergency_status()
    })

@app.route('/api/medications', methods=['GET', 'POST'])
def api_medications():
    if request.method == 'POST':
        data = request.get_json()
        if "ack_id" in data:
            meds = db_service.acknowledge_medication(data["ack_id"])
            return jsonify({"status": "SUCCESS", "medications": meds})
        
        name = data.get("name")
        dose = data.get("dose")
        time_str = data.get("time")
        new_med = db_service.add_medication(name, dose, time_str)
        return jsonify({"status": "SUCCESS", "medication": new_med})
        
    return jsonify(db_service.get_medications())

@app.route('/api/esp32/status', methods=['GET', 'POST'])
def api_esp32_status():
    if request.method == 'POST':
        data = request.get_json()
        if "device" in data and "state" in data:
            updated = db_service.update_device(data["device"], data["state"])
            return jsonify({"status": "SUCCESS", "devices": updated})
        if "ldr_value" in data:
            is_dark = esp32_bridge.process_ldr_reading(data["ldr_value"])
            return jsonify({"status": "SUCCESS", "ldr_dark": is_dark, "devices": db_service.get_devices()})
            
    return jsonify({
        "devices": db_service.get_devices(),
        "emergency": db_service.get_emergency_status()
    })

@app.route('/api/logs', methods=['GET'])
def api_logs():
    return jsonify(db_service.get_logs(limit=50))

@app.route('/api/sos/dismiss', methods=['POST'])
def api_sos_dismiss():
    res = db_service.dismiss_sos()
    return jsonify({"status": "SUCCESS", "emergency": res})

if __name__ == '__main__':
    print("=========================================================")
    print("[SERVER] FLASK AI AAC SYSTEM RUNNING AT: http://127.0.0.1:5050")
    print("=========================================================")
    app.run(host='0.0.0.0', port=5050, debug=True, use_reloader=False)
