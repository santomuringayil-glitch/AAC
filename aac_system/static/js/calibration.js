class CalibrationManager {
    constructor() {
        self.overlay = document.getElementById('calibration-overlay');
        self.target = document.getElementById('cal-target');
        self.stepText = document.getElementById('cal-step-text');
        self.progressFill = document.getElementById('cal-progress-fill');
        self.badge = document.getElementById('cal-badge');

        self.sequence = [
            { key: 'center', label: '1/5: Look at CENTER dot', pos: { x: 50, y: 50 } },
            { key: 'left',   label: '2/5: Look at LEFT dot',   pos: { x: 15, y: 50 } },
            { key: 'right',  label: '3/5: Look at RIGHT dot',  pos: { x: 85, y: 50 } },
            { key: 'up',     label: '4/5: Look at UP dot',     pos: { x: 50, y: 15 } },
            { key: 'down',   label: '5/5: Look at DOWN dot',   pos: { x: 50, y: 85 } }
        ];

        self.currentIndex = 0;
        self.isCalibrating = false;
        self.samples = [];
        self.calibratedPoints = {};
        self.currentRawGaze = { x: 0.5, y: 0.5 };

        document.getElementById('btn-start-cal')?.addEventListener('click', () => this.start());
    }

    updateRawGaze(rawX, rawY) {
        this.currentRawGaze = { x: rawX, y: rawY };
        if (this.isCalibrating) {
            this.samples.push(this.currentRawGaze);
        }
    }

    start() {
        this.isCalibrating = true;
        this.currentIndex = 0;
        this.calibratedPoints = {};
        document.getElementById('calibration-overlay').classList.remove('hidden');
        this.nextStep();
    }

    nextStep() {
        if (this.currentIndex >= this.sequence.length) {
            this.finish();
            return;
        }

        const step = this.sequence[this.currentIndex];
        document.getElementById('cal-step-text').innerText = step.label;
        
        const targetEl = document.getElementById('cal-target');
        targetEl.style.left = `${step.pos.x}%`;
        targetEl.style.top = `${step.pos.y}%`;

        this.samples = [];
        const progressFill = document.getElementById('cal-progress-fill');
        progressFill.style.width = '0%';

        let startTime = Date.now();
        const duration = 2000; // 2 seconds per target

        const interval = setInterval(() => {
            let elapsed = Date.now() - startTime;
            let percent = Math.min(100, (elapsed / duration) * 100);
            progressFill.style.width = `${percent}%`;

            if (elapsed >= duration) {
                clearInterval(interval);
                this.recordTarget(step.key);
                this.currentIndex++;
                setTimeout(() => this.nextStep(), 300);
            }
        }, 50);
    }

    recordTarget(key) {
        if (this.samples.length === 0) {
            this.calibratedPoints[key] = [0.5, 0.5];
            return;
        }

        const sumX = this.samples.reduce((acc, val) => acc + val.x, 0);
        const sumY = this.samples.reduce((acc, val) => acc + val.y, 0);
        const avgX = sumX / this.samples.length;
        const avgY = sumY / this.samples.length;

        this.calibratedPoints[key] = [avgX, avgY];
        console.log(`🎯 [Calibration Target Recorded] ${key}:`, [avgX, avgY]);
    }

    async finish() {
        this.isCalibrating = false;
        document.getElementById('calibration-overlay').classList.add('hidden');

        try {
            const res = await fetch('/api/calibrate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ points: this.calibratedPoints })
            });

            const data = await res.json();
            if (data.status === 'SUCCESS') {
                const badge = document.getElementById('cal-badge');
                badge.innerText = 'Calibrated';
                badge.className = 'badge badge-ok';
                console.log('✅ 5-Point Calibration Saved Successfully!');
            }
        } catch (err) {
            console.error('Failed to save calibration:', err);
        }
    }
}

window.calibrationManager = new CalibrationManager();
