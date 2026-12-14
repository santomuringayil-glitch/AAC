class CaregiverDashboard {
    constructor() {
        this.logRows = document.getElementById('activity-log-rows');
        this.sosBanner = document.getElementById('sos-banner');
        this.sosTimeDisplay = document.getElementById('sos-time-display');
        this.btnDismissSos = document.getElementById('btn-dismiss-sos');

        this.initEventListeners();
        this.startPollers();
    }

    initEventListeners() {
        this.btnDismissSos?.addEventListener('click', () => this.dismissSos());

        document.getElementById('btn-toggle-light')?.addEventListener('click', () => this.toggleDevice('light'));
        document.getElementById('btn-toggle-fan')?.addEventListener('click', () => this.toggleDevice('fan'));
        document.getElementById('btn-toggle-buzzer')?.addEventListener('click', () => this.toggleDevice('buzzer'));
        document.getElementById('btn-sim-ldr')?.addEventListener('click', () => this.simulateLdr());

        document.getElementById('med-form')?.addEventListener('submit', (e) => {
            e.preventDefault();
            this.addMedication();
        });

        document.getElementById('profile-form')?.addEventListener('submit', (e) => {
            e.preventDefault();
            this.updateProfile();
        });
    }

    startPollers() {
        this.pollAll();
        setInterval(() => this.pollAll(), 2500);
    }

    async pollAll() {
        await Promise.all([
            this.fetchLogs(),
            this.fetchDevicesAndSos(),
            this.fetchMedications()
        ]);
    }

    async fetchLogs() {
        try {
            const res = await fetch('/api/logs');
            const logs = await res.json();
            
            if (logs.length === 0) {
                this.logRows.innerHTML = '<tr><td colspan="4" class="text-center">No activity recorded yet.</td></tr>';
                return;
            }

            this.logRows.innerHTML = logs.map(l => `
                <tr>
                    <td><strong>${l.timestamp.split(' ')[1]}</strong> <small>${l.timestamp.split(' ')[0]}</small></td>
                    <td><span class="type-tag">${l.type}</span></td>
                    <td>${l.text}</td>
                    <td><code>${l.action}</code></td>
                </tr>
            `).join('');
        } catch (err) {}
    }

    async fetchDevicesAndSos() {
        try {
            const res = await fetch('/api/esp32/status');
            const data = await res.json();

            const dev = data.devices;
            document.getElementById('cg-light-state').innerText = dev.light ? 'ON' : 'OFF';
            document.getElementById('cg-fan-state').innerText = dev.fan ? 'ON' : 'OFF';
            document.getElementById('cg-buzzer-state').innerText = dev.buzzer ? 'ON' : 'OFF';
            document.getElementById('cg-ldr-state').innerText = dev.ldr_dark ? 'Low-Light (Dark)' : 'Normal';

            // Check SOS status
            if (data.emergency && data.emergency.active) {
                this.sosBanner.classList.remove('hidden');
                this.sosTimeDisplay.innerText = data.emergency.last_trigger || 'Just Now';
            } else {
                this.sosBanner.classList.add('hidden');
            }
        } catch (err) {}
    }

    async fetchMedications() {
        try {
            const res = await fetch('/api/medications');
            const list = await res.json();

            const medListEl = document.getElementById('med-list');
            if (list.length === 0) {
                medListEl.innerHTML = '<li class="text-center">No scheduled medications.</li>';
                return;
            }

            medListEl.innerHTML = list.map(m => `
                <li class="med-item">
                    <div>
                        <strong>${m.name}</strong> (${m.dose}) at <span>${m.time}</span>
                    </div>
                    <span class="${m.status === 'ACKNOWLEDGED' ? 'badge-ack' : 'badge-pending'}">
                        ${m.status === 'ACKNOWLEDGED' ? '✓ Ack' : '⏳ Pending'}
                    </span>
                </li>
            `).join('');
        } catch (err) {}
    }

    async toggleDevice(device) {
        try {
            const current = document.getElementById(`cg-${device}-state`).innerText === 'ON';
            await fetch('/api/esp32/status', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ device, state: !current })
            });
            this.fetchDevicesAndSos();
        } catch (err) {}
    }

    async simulateLdr() {
        try {
            const currentDark = document.getElementById('cg-ldr-state').innerText.includes('Low-Light');
            const ldrVal = currentDark ? 800 : 200; // 200 = dark
            await fetch('/api/esp32/status', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ldr_value: ldrVal })
            });
            this.fetchDevicesAndSos();
        } catch (err) {}
    }

    async addMedication() {
        const name = document.getElementById('med-input-name').value;
        const dose = document.getElementById('med-input-dose').value;
        const time = document.getElementById('med-input-time').value;

        try {
            await fetch('/api/medications', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, dose, time })
            });
            document.getElementById('med-form').reset();
            this.fetchMedications();
        } catch (err) {}
    }

    async updateProfile() {
        const name = document.getElementById('profile-input-name').value;
        const age = parseInt(document.getElementById('profile-input-age').value) || 42;

        try {
            const res = await fetch('/api/profile', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, age })
            });
            const data = await res.json();
            if (data.status === 'SUCCESS') {
                document.getElementById('patient-name-display').innerText = data.profile.name;
                alert(`Patient Profile updated! Patient "${data.profile.name}" is now displayed on the web interface.`);
            }
        } catch (err) {}
    }

    async dismissSos() {
        try {
            await fetch('/api/sos/dismiss', { method: 'POST' });
            this.sosBanner.classList.add('hidden');
        } catch (err) {}
    }
}

window.addEventListener('DOMContentLoaded', () => {
    window.cgDashboard = new CaregiverDashboard();
});
