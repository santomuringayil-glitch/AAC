class AACPatientApp {
    constructor() {
        this.cursor = document.getElementById('gaze-cursor');
        this.progressRing = document.getElementById('dwell-progress');
        this.cameraModal = document.getElementById('camera-modal');
        this.btnAllowCamera = document.getElementById('btn-allow-camera');

        this.gazeX = 0.5;
        this.gazeY = 0.5;
        this.dwellTarget = null;
        this.dwellStartTime = null;
        this.dwellDuration = 1200; // 1.2 seconds default dwell time
        this.maxRingOffset = 264;

        this.isProcessingDwell = false;
        this.synth = window.speechSynthesis;

        this.initCameraPermission();
        this.initCategoryTabs();
        this.initGazeSSE();
        this.startPollers();
    }

    initCameraPermission() {
        const enableTracking = () => {
            if (this.cameraModal) this.cameraModal.classList.add('hidden');
            if (this.cursor) this.cursor.classList.remove('hidden');
        };

        // Enable gaze tracking UI automatically since Python Flask backend streams video_feed
        enableTracking();

        this.btnAllowCamera?.addEventListener('click', () => {
            enableTracking();
            console.log('📷 Gaze tracking activated.');
        });
    }

    initCategoryTabs() {
        const tabs = document.querySelectorAll('.nav-tab');
        tabs.forEach(tab => {
            tab.addEventListener('click', () => {
                tabs.forEach(t => t.classList.remove('active'));
                tab.classList.add('active');

                const targetTab = tab.dataset.tab;
                document.querySelectorAll('.tab-content').forEach(content => {
                    content.classList.remove('active-tab');
                });
                document.getElementById(`tab-${targetTab}`)?.classList.add('active-tab');
            });
        });
    }

    initGazeSSE() {
        const evtSource = new EventSource('/stream/gaze');
        evtSource.onmessage = (e) => {
            const data = JSON.parse(e.data);
            this.gazeX = data.x;
            this.gazeY = data.y;

            // Feed raw coordinates to calibration manager
            window.calibrationManager?.updateRawGaze(data.raw_x, data.raw_y);

            // Move Gaze Cursor on Screen
            const screenX = this.gazeX * window.innerWidth;
            const screenY = this.gazeY * window.innerHeight;

            this.cursor.style.left = `${screenX}px`;
            this.cursor.style.top = `${screenY}px`;

            this.processDwellAt(screenX, screenY);
        };
    }

    processDwellAt(x, y) {
        // Find top gaze-card element at cursor coordinate
        const element = document.elementFromPoint(x, y);
        const targetCard = element ? element.closest('.gaze-card') : null;

        if (targetCard) {
            if (this.dwellTarget !== targetCard) {
                // New target focused
                if (this.dwellTarget) this.dwellTarget.classList.remove('gaze-target-active');
                this.dwellTarget = targetCard;
                this.dwellTarget.classList.add('gaze-target-active');
                this.dwellStartTime = Date.now();
                this.isProcessingDwell = false;
            } else if (!this.isProcessingDwell) {
                // Holding gaze on target
                const elapsed = Date.now() - this.dwellStartTime;
                const progress = Math.min(1.0, elapsed / this.dwellDuration);
                const offset = this.maxRingOffset * (1.0 - progress);
                this.progressRing.style.strokeDashoffset = offset;

                if (elapsed >= this.dwellDuration) {
                    this.isProcessingDwell = true;
                    this.triggerSelection(targetCard);
                }
            }
        } else {
            // Looking at empty background
            if (this.dwellTarget) {
                this.dwellTarget.classList.remove('gaze-target-active');
                this.dwellTarget = null;
            }
            this.dwellStartTime = null;
            this.progressRing.style.strokeDashoffset = this.maxRingOffset;
        }
    }

    triggerSelection(card) {
        // Reset progress ring
        this.progressRing.style.strokeDashoffset = this.maxRingOffset;

        // Visual flash indication
        card.style.transform = 'scale(1.08)';
        setTimeout(() => card.style.transform = '', 200);

        // Check if tab switch card
        if (card.classList.contains('nav-tab')) {
            card.click();
            return;
        }

        // Check if medication acknowledge
        if (card.dataset.action === 'MED_ACK') {
            this.acknowledgeMedication();
            return;
        }

        // Check if Back to Main menu action
        if (card.dataset.action === 'NAV_BACK') {
            const speech = card.dataset.speech || "Going back to main menu";
            this.speakText(speech);
            const commTab = document.querySelector('.nav-tab[data-tab="comm"]');
            if (commTab) commTab.click();
            return;
        }


        const type = card.dataset.type;
        const text = card.dataset.text;
        const speech = card.dataset.speech || text;
        const action = card.dataset.action;

        // 1. Text-to-Speech Feedback
        this.speakText(speech);

        // 2. Dispatch API Command to Backend
        fetch('/api/command', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ type, text, action })
        }).then(res => res.json()).then(data => {
            this.updateHeaderDeviceBadges(data.devices);
        });
    }

    speakText(phrase) {
        if (!this.synth) return;
        this.synth.cancel(); // Stop ongoing speech
        const utterance = new SpeechSynthesisUtterance(phrase);
        utterance.rate = 0.95;
        utterance.pitch = 1.0;
        this.synth.speak(utterance);
    }

    async acknowledgeMedication() {
        const medModal = document.getElementById('medication-modal');
        const medId = medModal.dataset.medId;
        if (!medId) return;

        try {
            await fetch('/api/medications', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ack_id: medId })
            });
            medModal.classList.add('hidden');
            this.speakText("Medication acknowledged. Thank you!");
        } catch (err) {
            console.error("Failed to acknowledge medication:", err);
        }
    }

    startPollers() {
        // Poll status every 3 seconds
        setInterval(() => this.pollStatus(), 3000);
        // Poll medications every 5 seconds
        setInterval(() => this.pollMedications(), 5000);
    }

    async pollStatus() {
        try {
            const res = await fetch('/api/esp32/status');
            const data = await res.json();
            this.updateHeaderDeviceBadges(data.devices);
            
            // Check calibration status
            const calRes = await fetch('/api/calibrate');
            const calData = await calRes.json();
            const badge = document.getElementById('cal-badge');
            if (calData.is_calibrated) {
                badge.innerText = 'Calibrated';
                badge.className = 'badge badge-ok';
            } else {
                badge.innerText = 'Uncalibrated';
                badge.className = 'badge badge-warn';
            }

            // Real-time Patient Name banner update
            const profRes = await fetch('/api/profile');
            const profData = await profRes.json();
            const pBanner = document.getElementById('patient-name-banner');
            if (pBanner && profData.name) {
                pBanner.innerText = profData.name;
            }
        } catch (err) {}
    }

    async pollMedications() {
        try {
            const res = await fetch('/api/medications');
            const list = await res.json();

            const pending = list.find(m => m.status === 'PENDING');
            const medModal = document.getElementById('medication-modal');

            if (pending && medModal.classList.contains('hidden')) {
                medModal.dataset.medId = pending.id;
                document.getElementById('med-name').innerText = pending.name;
                document.getElementById('med-dose').innerText = pending.dose;
                medModal.classList.remove('hidden');
                this.speakText(`Scheduled Medication Reminder: ${pending.name}, ${pending.dose}. Please gaze to acknowledge.`);
            }
        } catch (err) {}
    }

    updateHeaderDeviceBadges(devices) {
        if (!devices) return;
        const bLight = document.getElementById('status-light');
        const bFan = document.getElementById('status-fan');
        const bLdr = document.getElementById('status-ldr');

        if (bLight) {
            bLight.innerText = devices.light ? 'Light ON' : 'Light OFF';
            bLight.className = `badge ${devices.light ? 'badge-ok' : 'badge-off'}`;
        }
        if (bFan) {
            bFan.innerText = devices.fan ? 'Fan ON' : 'Fan OFF';
            bFan.className = `badge ${devices.fan ? 'badge-ok' : 'badge-off'}`;
        }
        if (bLdr) {
            bLdr.innerText = devices.ldr_dark ? 'LDR Low-Light' : 'LDR Normal';
            bLdr.className = `badge ${devices.ldr_dark ? 'badge-warn' : 'badge-ok'}`;
        }
    }
}

window.addEventListener('DOMContentLoaded', () => {
    window.aacApp = new AACPatientApp();
});
