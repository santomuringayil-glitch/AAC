import os
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

PDF_PATH = os.path.join(os.path.dirname(__file__), "AAC_System_Algorithms_Explanation.pdf")

def generate_pdf():
    doc = SimpleDocTemplate(
        PDF_PATH,
        pagesize=letter,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()

    # Custom Color Palette
    c_primary = colors.HexColor("#0f172a") # Dark Slate
    c_accent = colors.HexColor("#2563eb")  # Royal Blue
    c_sub = colors.HexColor("#475569")     # Subtitle Gray
    c_border = colors.HexColor("#cbd5e1")  # Border Gray

    # Custom Paragraph Styles
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Title'],
        fontName='Helvetica-Bold',
        fontSize=22,
        leading=26,
        textColor=c_primary,
        alignment=0,
        spaceAfter=6
    )

    subtitle_style = ParagraphStyle(
        'DocSubTitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=11,
        leading=15,
        textColor=c_sub,
        spaceAfter=15
    )

    h1_style = ParagraphStyle(
        'Heading1_Custom',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=17,
        textColor=c_accent,
        spaceBefore=12,
        spaceAfter=4
    )

    body_style = ParagraphStyle(
        'Body_Custom',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=4
    )

    bullet_style = ParagraphStyle(
        'Bullet_Custom',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#334155"),
        leftIndent=15,
        spaceAfter=3
    )

    code_style = ParagraphStyle(
        'Code_Custom',
        parent=styles['Code'],
        fontName='Courier',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#0f172a"),
        backColor=colors.HexColor("#f1f5f9"),
        borderColor=c_border,
        borderWidth=0.5,
        borderPadding=5,
        spaceBefore=3,
        spaceAfter=6
    )

    story = []

    # Title Banner
    story.append(Paragraph("AI-Powered AAC System - Algorithms Manual", title_style))
    story.append(Paragraph("Detailed Step-by-Step Technical & Mathematical Explanation of All 10 System Algorithms", subtitle_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=c_accent, spaceBefore=0, spaceAfter=12))

    algorithms = [
        {
            "num": "1",
            "name": "BlazeFace Face Detection Algorithm",
            "role": "Real-time 2D face detection on input webcam video frames.",
            "steps": [
                "<b>Step 1 (Input Frame Acquisition):</b> Captures raw BGR video frame from webcam (640 x 480 resolution).",
                "<b>Step 2 (Feature Map Extraction):</b> Downsamples frame through depthwise separable 2D convolutional layers.",
                "<b>Step 3 (Single-Shot Bounding Box Regression):</b> Predicts 2D face anchor boxes and confidence score.",
                "<b>Step 4 (Non-Maximum Suppression / NMS):</b> Filters overlapping candidate boxes and retains the single highest-confidence face bounding region.",
                "<b>Step 5 (Output):</b> Passes cropped face Region of Interest (ROI) to the 3D landmark regressor."
            ],
            "formula": "Confidence = Sigmoid(W^T * X + b) >= 0.60"
        },
        {
            "num": "2",
            "name": "MediaPipe 3D Face Mesh DNN Algorithm",
            "role": "3D facial surface mesh & iris center regression.",
            "steps": [
                "<b>Step 1 (3D Mesh Alignment):</b> Takes cropped face ROI and fits a 3D surface mesh containing 468 facial landmark coordinates (x, y, z).",
                "<b>Step 2 (Sub-Iris Attention Sub-Network):</b> Passes left and right eye ROIs through a specialized attention model.",
                "<b>Step 3 (Iris Landmark Regression):</b> Predicts sub-pixel 3D iris sphere boundaries (Landmarks 468-472 for Left Iris, 473-477 for Right Iris).",
                "<b>Step 4 (Iris Center Calculation):</b> Computes spatial centroid: Iris_Center = (1/5) * Sum(P_i) for i in [468..472].",
                "<b>Step 5 (Output):</b> Returns normalized sub-pixel iris center coordinates."
            ],
            "formula": "Iris_Center = (1/5) * Sum_{i=1}^{5} (x_i, y_i)"
        },
        {
            "num": "3",
            "name": "Contrast Limited Adaptive Histogram Equalization (CLAHE)",
            "role": "Low-light image enhancement & eyeglass glare reduction.",
            "steps": [
                "<b>Step 1 (Color Space Conversion):</b> Converts BGR image frame into LAB Color Space (L: Lightness, A: Red-Green, B: Yellow-Blue).",
                "<b>Step 2 (Tile Grid Decomposition):</b> Divides the Lightness (L) channel into 8 x 8 contextual tile grids.",
                "<b>Step 3 (Histogram Clipping):</b> Calculates local intensity histogram for each tile and clips counts exceeding Clip Limit (2.5) to prevent noise amplification.",
                "<b>Step 4 (Bilinear Interpolation):</b> Redistributes clipped pixels and smoothly interpolates histogram boundaries between adjacent tiles.",
                "<b>Step 5 (Reconstruction & Output):</b> Recombines enhanced L channel with A, B channels and converts back to BGR space."
            ],
            "formula": "Histogram_Clipped(i) = min(Hist(i), ClipLimit)"
        },
        {
            "num": "4",
            "name": "Eye Aspect Ratio (EAR) Blink Rejection Algorithm",
            "role": "Blink detection and cursor stabilization filter.",
            "steps": [
                "<b>Step 1 (Landmark Extraction):</b> Extracts top, bottom, inner, and outer eyelid coordinates for Left Eye (33, 133, 159, 145) and Right Eye (362, 263, 386, 374).",
                "<b>Step 2 (EAR Computation):</b> Calculates vertical vs horizontal Euclidean distance ratio: EAR = ||P_top - P_bottom|| / ||P_outer - P_inner||.",
                "<b>Step 3 (Average EAR Calculation):</b> Computes mean Eye Aspect Ratio: EAR_avg = (EAR_left + EAR_right) / 2.0.",
                "<b>Step 4 (Threshold Evaluation):</b> Evaluates if EAR_avg < 0.18 (indicating eye closure/blink).",
                "<b>Step 5 (Blink Freezing):</b> If blink is detected, ignores current iris coordinates and holds last steady gaze position to prevent cursor jumps."
            ],
            "formula": "EAR = ||P_top - P_bottom|| / ||P_outer - P_inner|| (Threshold = 0.18)"
        },
        {
            "num": "5",
            "name": "Binocular Dual-Iris Averaging & Fallback Algorithm",
            "role": "Dual-eye gaze fusion & single-eye eyeglass glare fallback.",
            "steps": [
                "<b>Step 1 (Independent Eye Processing):</b> Calculates pupil ratio for Left Eye (r_left) and Right Eye (r_right) relative to inner/outer corners.",
                "<b>Step 2 (Eye Validity Inspection):</b> Evaluates left_valid = (EAR_left > 0.15) and right_valid = (EAR_right > 0.15).",
                "<b>Step 3 (Binocular Fusion):</b> If both eyes are valid, computes binocular mean: Raw_X = (r_left_x + r_right_x) / 2.0.",
                "<b>Step 4 (Single-Eye Fallback):</b> If one eye is obscured by eyeglass glare, seamlessly falls back to the single clear eye.",
                "<b>Step 5 (Output):</b> Produces a stable, noise-reduced gaze coordinate."
            ],
            "formula": "Raw_X = (Ratio_Left + Ratio_Right) / 2.0"
        },
        {
            "num": "6",
            "name": "Piecewise Smoothstep 5-Point Calibration Algorithm",
            "role": "Personalized gaze-to-screen coordinate transformation.",
            "steps": [
                "<b>Step 1 (Calibration Sample Collection):</b> Collects raw gaze samples while user focuses on 5 dots (Center, Left, Right, Up, Down).",
                "<b>Step 2 (Bounds Recording):</b> Computes mean raw gaze coordinates for Center (c_x, c_y), Left (l_x), Right (r_x), Up (u_y), Down (d_y).",
                "<b>Step 3 (Normalized Input Offset):</b> Calculates relative displacement: t = (raw_x - c_x) / range_in.",
                "<b>Step 4 (Smoothstep Non-Linear Interpolation):</b> Applies Smoothstep curve S(t) = 3t^2 - 2t^3 to map non-linear eye curvature.",
                "<b>Step 5 (Screen Coordinates Output):</b> Yields calibrated screen ratios (0.0 to 1.0) tailored to patient prescription lenses."
            ],
            "formula": "S(t) = 3*t^2 - 2*t^3  where t = (x - x_min) / (x_max - x_min)"
        },
        {
            "num": "7",
            "name": "Adaptive Exponential Moving Average (EMA) Filter",
            "role": "Gaze cursor smoothing & micro-tremor elimination.",
            "steps": [
                "<b>Step 1 (Velocity Calculation):</b> Measures instantaneous cursor displacement: delta = |calib_x - smooth_x| + |calib_y - smooth_y|.",
                "<b>Step 2 (Dynamic Alpha Scaling):</b> Scales smoothing factor alpha = clip(0.20 + delta * 1.5, 0.15, 0.60).",
                "<b>Step 3 (Exponential Smoothing):</b> Applies EMA update formula: Smooth_X_t = alpha * Calib_X_t + (1 - alpha) * Smooth_X_{t-1}.",
                "<b>Step 4 (Tremor Suppression):</b> When gaze is stationary (delta low), alpha drops to 0.15, holding cursor rock-solid.",
                "<b>Step 5 (Saccade Tracking):</b> When gaze moves quickly (delta high), alpha jumps to 0.60, keeping movement fast and responsive."
            ],
            "formula": "Smooth_X_t = alpha * Calib_X_t + (1 - alpha) * Smooth_X_{t-1}"
        },
        {
            "num": "8",
            "name": "Viola-Jones Haar Cascade Classifier Algorithm",
            "role": "Fallback OpenCV face and pupil localization.",
            "steps": [
                "<b>Step 1 (Integral Image Computation):</b> Converts gray image into integral image for ultra-fast rectangular sum evaluation.",
                "<b>Step 2 (Haar Feature Extraction):</b> Evaluates edge, line, and center-surround rectangular features across multi-scale windows.",
                "<b>Step 3 (AdaBoost Cascade Evaluation):</b> Passes window candidates through cascaded strong classifiers to reject non-face regions.",
                "<b>Step 4 (Pupil Thresholding):</b> Applies binary inverted thresholding on Eye ROI to locate pupil center centroid.",
                "<b>Step 5 (Output):</b> Provides fallback pupil ratios if deep neural network inference drops."
            ],
            "formula": "Feature_Value = Sum(Rect_Dark) - Sum(Rect_Light)"
        },
        {
            "num": "9",
            "name": "Dwell-Time Selection State Machine Algorithm",
            "role": "Hands-free AAC card selection mechanism.",
            "steps": [
                "<b>Step 1 (Gaze Collision Detection):</b> Performs 2D point-in-box testing (document.elementFromPoint(x, y)) to identify target .gaze-card.",
                "<b>Step 2 (State Machine Initialization):</b> If cursor enters new card, resets timer and sets State = FOCUSING.",
                "<b>Step 3 (Progress Ring Fill):</b> Calculates elapsed dwell time. Updates SVG ring fill ratio = elapsed / 1200ms.",
                "<b>Step 4 (Selection Confirmation):</b> Upon reaching 1200ms (100% fill), sets State = TRIGGERED and fires card action.",
                "<b>Step 5 (TTS & Event Dispatch):</b> Executes Text-to-Speech audio output, dispatches API command, and resets timer."
            ],
            "formula": "Progress = min(1.0, Elapsed_Time / 1200ms)"
        },
        {
            "num": "10",
            "name": "LDR Ambient Hysteresis Thresholding Algorithm",
            "role": "Smart Home low-light sensor auto-illumination.",
            "steps": [
                "<b>Step 1 (Analog LDR Sampling):</b> Reads ambient light sensor value (0 to 1023) via ESP32 pin 34.",
                "<b>Step 2 (Hysteresis Comparison):</b> Compares reading against lower threshold (400) and upper threshold (500).",
                "<b>Step 3 (State Transition):</b> If LDR < 400 (Dark), transitions state to LOW_LIGHT_ACTIVE.",
                "<b>Step 4 (Hardware Actuation):</b> Activates LED illuminator pin 12 and sends CLAHE_ENABLE command to Flask server.",
                "<b>Step 5 (Flicker Prevention):</b> Hysteresis deadband prevents rapid toggling under boundary lighting conditions."
            ],
            "formula": "State = LOW_LIGHT if LDR < 400 else NORMAL (Hysteresis = 100)"
        }
    ]

    for alg in algorithms:
        story.append(Paragraph(f"Algorithm {alg['num']}: {alg['name']}", h1_style))
        story.append(Paragraph(f"<b>Primary Role:</b> {alg['role']}", body_style))
        
        story.append(Paragraph("<b>Step-by-Step Execution Workflow:</b>", body_style))
        for step in alg['steps']:
            story.append(Paragraph(f"• {step}", bullet_style))
            
        story.append(Spacer(1, 2))
        story.append(Paragraph(f"<b>Mathematical Equation / Logic:</b>", body_style))
        story.append(Paragraph(f"<code>{alg['formula']}</code>", code_style))
        story.append(Spacer(1, 6))

    doc.build(story)
    print(f"[PDF] PDF Successfully Generated at: {PDF_PATH}")

if __name__ == '__main__':
    generate_pdf()
