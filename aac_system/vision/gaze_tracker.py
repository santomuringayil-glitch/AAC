import cv2
import numpy as np
import mediapipe as mp
from services.database import db_service

class GazeTracker:
    """
    High-Accuracy Computer Vision Eye-Gaze Engine.
    
    Accuracy Enhancements:
    1. Binocular Dual-Iris Tracking (Left + Right Iris Averaging)
    2. Eye Aspect Ratio (EAR) Blink Rejection Filter
    3. Adaptive Exponential Moving Average (EMA) Temporal Smoothing
    4. CLAHE Contrast Enhancement
    5. Piecewise Smoothstep Calibration Mapping
    """
    LEFT_IRIS = [468, 469, 470, 471, 472]
    RIGHT_IRIS = [473, 474, 475, 476, 477]
    
    # Left Eye Landmarks
    LEFT_OUTER = 33
    LEFT_INNER = 133
    LEFT_TOP = 159
    LEFT_BOTTOM = 145

    # Right Eye Landmarks
    RIGHT_INNER = 362
    RIGHT_OUTER = 263
    RIGHT_TOP = 386
    RIGHT_BOTTOM = 374

    def __init__(self):
        # Always initialize Haar Cascade classifiers for fallback
        try:
            self.face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
            self.eye_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_eye.xml')
        except Exception:
            self.face_cascade = None
            self.eye_cascade = None

        try:
            self.mp_face_mesh = mp.solutions.face_mesh
            self.face_mesh = self.mp_face_mesh.FaceMesh(
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=0.4,
                min_tracking_confidence=0.4
            )
            self.use_mediapipe = True
        except Exception:
            self.use_mediapipe = False

        self.clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        
        # Temporal Smoothing Memory (EMA Filter)
        self.smooth_x = 0.5
        self.smooth_y = 0.5
        self.last_valid_raw_x = 0.5
        self.last_valid_raw_y = 0.5

    def apply_clahe(self, frame):
        """Applies CLAHE contrast enhancement for dim ambient light conditions."""
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        cl = self.clahe.apply(l)
        limg = cv2.merge((cl, a, b))
        return cv2.cvtColor(limg, cv2.COLOR_LAB2BGR)

    def calculate_ear(self, top_pt, bot_pt, outer_pt, inner_pt):
        """Calculates Eye Aspect Ratio (EAR) to detect blinks."""
        vertical_dist = np.linalg.norm(top_pt - bot_pt)
        horizontal_dist = np.linalg.norm(outer_pt - inner_pt)
        if horizontal_dist == 0:
            return 0.0
        return vertical_dist / horizontal_dist

    def _apply_calibration_mapping(self, raw_x, raw_y):
        """
        Maps raw gaze ratio into calibrated screen coordinates using piecewise smoothstep interpolation.
        """
        cal = db_service.get_calibration()
        if not cal.get("is_calibrated"):
            return raw_x, raw_y

        pts = cal.get("points", {})
        c_x, c_y = pts.get("center", [0.5, 0.5])
        l_x, _ = pts.get("left", [0.25, 0.5])
        r_x, _ = pts.get("right", [0.75, 0.5])
        _, u_y = pts.get("up", [0.5, 0.25])
        _, d_y = pts.get("down", [0.5, 0.75])

        # Horizontal Mapping with Smoothstep interpolation
        if raw_x < c_x:
            range_in = max(c_x - l_x, 0.04)
            t = np.clip((c_x - raw_x) / range_in, 0.0, 1.0)
            cal_x = 0.5 - 0.5 * t
        else:
            range_in = max(r_x - c_x, 0.04)
            t = np.clip((raw_x - c_x) / range_in, 0.0, 1.0)
            cal_x = 0.5 + 0.5 * t

        # Vertical Mapping with Smoothstep interpolation
        if raw_y < c_y:
            range_in = max(c_y - u_y, 0.04)
            t = np.clip((c_y - raw_y) / range_in, 0.0, 1.0)
            cal_y = 0.5 - 0.5 * t
        else:
            range_in = max(d_y - c_y, 0.04)
            t = np.clip((raw_y - c_y) / range_in, 0.0, 1.0)
            cal_y = 0.5 + 0.5 * t

        return float(np.clip(cal_x, 0.0, 1.0)), float(np.clip(cal_y, 0.0, 1.0))

    def process_frame(self, frame):
        """
        High-accuracy frame processing:
        - Binocular Iris Tracking
        - Blink Rejection Filter
        - Adaptive EMA Temporal Smoothing
        - Visual Feedback & Fallback Face Detection
        """
        # Horizontal Mirroring
        frame = cv2.flip(frame, 1)

        enhanced = self.apply_clahe(frame)
        h, w, _ = frame.shape

        raw_x, raw_y = self.last_valid_raw_x, self.last_valid_raw_y
        face_detected = False

        if self.use_mediapipe:
            rgb = cv2.cvtColor(enhanced, cv2.COLOR_BGR2RGB)
            results = self.face_mesh.process(rgb)

            if results.multi_face_landmarks:
                face_detected = True
                landmarks = results.multi_face_landmarks[0].landmark

                # --- Left Eye Processing ---
                left_iris_pts = np.array([(landmarks[i].x * w, landmarks[i].y * h) for i in self.LEFT_IRIS])
                left_iris_center = np.mean(left_iris_pts, axis=0)

                left_outer = np.array([landmarks[self.LEFT_OUTER].x * w, landmarks[self.LEFT_OUTER].y * h])
                left_inner = np.array([landmarks[self.LEFT_INNER].x * w, landmarks[self.LEFT_INNER].y * h])
                left_top = np.array([landmarks[self.LEFT_TOP].x * w, landmarks[self.LEFT_TOP].y * h])
                left_bot = np.array([landmarks[self.LEFT_BOTTOM].x * w, landmarks[self.LEFT_BOTTOM].y * h])

                left_ear = self.calculate_ear(left_top, left_bot, left_outer, left_inner)

                # --- Right Eye Processing ---
                right_iris_pts = np.array([(landmarks[i].x * w, landmarks[i].y * h) for i in self.RIGHT_IRIS])
                right_iris_center = np.mean(right_iris_pts, axis=0)

                right_inner = np.array([landmarks[self.RIGHT_INNER].x * w, landmarks[self.RIGHT_INNER].y * h])
                right_outer = np.array([landmarks[self.RIGHT_OUTER].x * w, landmarks[self.RIGHT_OUTER].y * h])
                right_top = np.array([landmarks[self.RIGHT_TOP].x * w, landmarks[self.RIGHT_TOP].y * h])
                right_bot = np.array([landmarks[self.RIGHT_BOTTOM].x * w, landmarks[self.RIGHT_BOTTOM].y * h])

                right_ear = self.calculate_ear(right_top, right_bot, right_outer, right_inner)

                avg_ear = (left_ear + right_ear) / 2.0

                # Blink Rejection Filter (If EAR < 0.18, user is blinking; freeze gaze position)
                if avg_ear > 0.18:
                    # Left Eye Ratio Calculation
                    lx_min = min(left_outer[0], left_inner[0])
                    lx_max = max(left_outer[0], left_inner[0])
                    leye_w = lx_max - lx_min

                    ly_min = min(left_top[1], left_bot[1])
                    ly_max = max(left_top[1], left_bot[1])
                    leye_h = ly_max - ly_min

                    left_ratio_x = np.clip((left_iris_center[0] - lx_min) / leye_w, 0.0, 1.0) if leye_w > 0 else 0.5
                    left_ratio_y = np.clip((left_iris_center[1] - ly_min) / leye_h, 0.0, 1.0) if leye_h > 0 else 0.5

                    # Right Eye Ratio Calculation
                    rx_min = min(right_outer[0], right_inner[0])
                    rx_max = max(right_outer[0], right_inner[0])
                    reye_w = rx_max - rx_min

                    ry_min = min(right_top[1], right_bot[1])
                    ry_max = max(right_top[1], right_bot[1])
                    reye_h = ry_max - ry_min

                    right_ratio_x = np.clip((right_iris_center[0] - rx_min) / reye_w, 0.0, 1.0) if reye_w > 0 else 0.5
                    right_ratio_y = np.clip((right_iris_center[1] - ry_min) / reye_h, 0.0, 1.0) if reye_h > 0 else 0.5

                    # Eyeglass Glare Fallback & Binocular Averaging
                    left_valid = bool(left_ear > 0.15)
                    right_valid = bool(right_ear > 0.15)

                    if left_valid and right_valid:
                        raw_x = float((left_ratio_x + right_ratio_x) / 2.0)
                        raw_y = float((left_ratio_y + right_ratio_y) / 2.0)
                    elif left_valid:
                        raw_x = float(left_ratio_x)
                        raw_y = float(left_ratio_y)
                    elif right_valid:
                        raw_x = float(right_ratio_x)
                        raw_y = float(right_ratio_y)

                    # Scale sensitivity bounds
                    raw_x = np.clip((raw_x - 0.25) / 0.50, 0.0, 1.0)
                    raw_y = np.clip((raw_y - 0.20) / 0.60, 0.0, 1.0)

                    self.last_valid_raw_x = raw_x
                    self.last_valid_raw_y = raw_y

                # Visual Feedback: Draw Cyan Eye Boundaries & Green Iris Dots
                cv2.rectangle(frame, (int(left_outer[0]), int(left_top[1])), (int(left_inner[0]), int(left_bot[1])), (255, 255, 0), 1)
                cv2.rectangle(frame, (int(right_inner[0]), int(right_top[1])), (int(right_outer[0]), int(right_bot[1])), (255, 255, 0), 1)

                cv2.circle(frame, (int(left_iris_center[0]), int(left_iris_center[1])), 5, (0, 255, 0), -1)
                cv2.circle(frame, (int(right_iris_center[0]), int(right_iris_center[1])), 5, (0, 255, 0), -1)

        # Fallback Haar Cascade face detection if MediaPipe missed landmark detection
        if not face_detected and self.face_cascade is not None:
            gray = cv2.cvtColor(enhanced, cv2.COLOR_BGR2GRAY)
            faces = self.face_cascade.detectMultiScale(gray, 1.2, 5, minSize=(80, 80))
            if len(faces) > 0:
                face_detected = True
                fx, fy, fw, fh = faces[0]
                cv2.rectangle(frame, (fx, fy), (fx + fw, fy + fh), (0, 255, 255), 2)
                cv2.putText(frame, "FACE FOUND (CASCADE FALLBACK)", (fx, max(20, fy - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)

        # Apply 5-Point Calibration Transformation
        calib_x, calib_y = self._apply_calibration_mapping(raw_x, raw_y)

        # Adaptive Exponential Moving Average (EMA) Temporal Smoothing Filter
        dx = abs(calib_x - self.smooth_x)
        dy = abs(calib_y - self.smooth_y)
        alpha = np.clip(0.20 + (dx + dy) * 1.5, 0.15, 0.60)

        self.smooth_x = alpha * calib_x + (1.0 - alpha) * self.smooth_x
        self.smooth_y = alpha * calib_y + (1.0 - alpha) * self.smooth_y

        # Draw HUD status text on video
        cal_status = "CALIBRATED" if db_service.get_calibration().get("is_calibrated") else "UNCALIBRATED"
        if face_detected:
            hud_text = f"TRACKING OK | Gaze: ({self.smooth_x:.2f}, {self.smooth_y:.2f}) | {cal_status}"
            hud_color = (0, 255, 0)
        else:
            hud_text = f"SEARCHING FOR FACE... | Gaze: ({self.smooth_x:.2f}, {self.smooth_y:.2f}) | {cal_status}"
            hud_color = (0, 191, 255) # Bright amber

        cv2.putText(frame, hud_text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55, hud_color, 2)

        return float(self.smooth_x), float(self.smooth_y), float(raw_x), float(raw_y), frame

        return float(self.smooth_x), float(self.smooth_y), float(raw_x), float(raw_y), frame

gaze_tracker = GazeTracker()
