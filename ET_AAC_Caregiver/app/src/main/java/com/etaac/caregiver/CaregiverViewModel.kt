package com.etaac.caregiver

import android.app.Application
import android.content.Context
import android.content.Intent
import android.os.Build
import android.speech.tts.TextToSpeech
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.Locale

data class UiBanner(
    val text: String,
    val isError: Boolean = false
)

class CaregiverViewModel(application: Application) : AndroidViewModel(application), TextToSpeech.OnInitListener {

    private val prefs = application.getSharedPreferences(AlertNotifications.PREFS_NAME, Context.MODE_PRIVATE)
    private val api = AacApiClient()

    private val _serverUrl = MutableStateFlow(loadInitialServerUrl())
    val serverUrl: StateFlow<String> = _serverUrl.asStateFlow()

    private val _bgMonitorEnabled = MutableStateFlow(prefs.getBoolean(AlertNotifications.KEY_BG_MONITOR, true))
    val bgMonitorEnabled: StateFlow<Boolean> = _bgMonitorEnabled.asStateFlow()

    private val bleManager = SmartHomeBleManager(application)
    val phoneBleState: StateFlow<PhoneBleState> = bleManager.state

    private val _state = MutableStateFlow(AacState())
    val state: StateFlow<AacState> = _state.asStateFlow()

    private val _operations = MutableStateFlow<List<PatientOperation>>(emptyList())
    val operations: StateFlow<List<PatientOperation>> = _operations.asStateFlow()

    private val _voiceEnabled = MutableStateFlow(true)
    val voiceEnabled: StateFlow<Boolean> = _voiceEnabled.asStateFlow()

    private val _authError = MutableStateFlow("")
    val authError: StateFlow<String> = _authError.asStateFlow()

    private val _authSuccess = MutableStateFlow("")
    val authSuccess: StateFlow<String> = _authSuccess.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private val _banner = MutableStateFlow<UiBanner?>(null)
    val banner: StateFlow<UiBanner?> = _banner.asStateFlow()

    private var tts: TextToSpeech? = TextToSpeech(application, this)
    private var ttsReady = false
    private var lastOpsPollMs = 0L
    private var consecutiveFailures = 0
    private var pollJob: Job? = null

    init {
        AlertNotifications.ensureChannels(application)
        startPolling()
    }

    private fun isEmulator(): Boolean {
        val fp = Build.FINGERPRINT.lowercase(Locale.US)
        val model = Build.MODEL.lowercase(Locale.US)
        val hw = Build.HARDWARE.lowercase(Locale.US)
        return fp.contains("generic") || fp.contains("emulator") ||
            model.contains("emulator") || model.contains("sdk_gphone") ||
            hw.contains("ranchu") || hw.contains("goldfish")
    }

    private fun loadInitialServerUrl(): String {
        val saved = prefs.getString("server_url", null)
        if (!saved.isNullOrBlank()) return saved
        return if (isEmulator()) "http://10.0.2.2:5000" else "http://192.168.1.4:5000"
    }

    fun setServerUrl(url: String) {
        val clean = url.trim().trimEnd('/')
        if (clean.isNotEmpty()) {
            prefs.edit().putString("server_url", clean).apply()
            _serverUrl.value = clean
            _authError.value = ""
            pollOnce(forceOps = true)
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            tts?.language = Locale.US
            ttsReady = true
        }
    }

    fun toggleVoice() {
        val next = !_voiceEnabled.value
        _voiceEnabled.value = next
        if (next) speakOut("Caregiver phone voice enabled")
    }

    fun speakOut(text: String, urgent: Boolean = false) {
        if (!ttsReady || text.isBlank()) return
        val spoken = if (urgent) "Emergency alert from patient: $text" else text
        tts?.speak(spoken, TextToSpeech.QUEUE_FLUSH, null, "aac_${System.currentTimeMillis()}")
    }

    private fun syncBackgroundMonitor(unlocked: Boolean) {
        val ctx = getApplication<Application>()
        val wantRun = unlocked && _bgMonitorEnabled.value
        runCatching {
            val intent = Intent(ctx, AlertMonitorService::class.java)
            if (wantRun) {
                if (!AlertMonitorService.isRunning) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        ctx.startForegroundService(intent)
                    } else {
                        ctx.startService(intent)
                    }
                }
            } else if (AlertMonitorService.isRunning) {
                ctx.stopService(intent)
            }
        }
    }

    fun setBgMonitorEnabled(enabled: Boolean) {
        _bgMonitorEnabled.value = enabled
        prefs.edit().putBoolean(AlertNotifications.KEY_BG_MONITOR, enabled).apply()
        syncBackgroundMonitor(_state.value.cgUnlocked)
        _banner.value = UiBanner(
            if (enabled) "Background phone alert monitor enabled" else "Background phone alert monitor turned off",
            isError = false
        )
    }

    private fun playToneAndNotify(msg: AacMessage, patientName: String) {
        val ctx = getApplication<Application>()
        AlertNotifications.playAlertSoundAndVibrate(ctx, msg.urgent)
        AlertNotifications.postMessageNotification(ctx, msg, patientName)
    }

    private fun startPolling() {
        pollJob?.cancel()
        pollJob = viewModelScope.launch(Dispatchers.IO) {
            while (isActive) {
                pollOnce(forceOps = false)
                delay(700L)
            }
        }
    }

    fun pollOnce(forceOps: Boolean = false) {
        viewModelScope.launch(Dispatchers.IO) {
            val url = _serverUrl.value
            val res = api.get(url, "/api/state")
            if (res.ok && res.json.length() > 0) {
                consecutiveFailures = 0
                val parsed = AacState.fromJson(res.json)
                if (parsed.cgUnlocked) {
                    AlertNotifications.syncAlarmState(getApplication(), parsed)
                    val newest = parsed.messages.firstOrNull()
                    if (AlertNotifications.shouldNotifyAndMark(getApplication(), newest, parsed.messages)) {
                        newest?.let { msg ->
                            playToneAndNotify(msg, parsed.patientName)
                            if (_voiceEnabled.value) {
                                val prefix = when {
                                    msg.isMedication -> ""
                                    msg.urgent -> ""
                                    else -> "Patient says: "
                                }
                                speakOut(prefix + msg.text, urgent = msg.urgent && !msg.isMedication)
                            }
                        }
                    }
                } else {
                    AlertNotifications.stopAlarm(getApplication())
                }
                _state.value = parsed
                syncBackgroundMonitor(parsed.cgUnlocked)
                val now = System.currentTimeMillis()
                if (parsed.cgUnlocked && (forceOps || now - lastOpsPollMs > 2500L)) {
                    lastOpsPollMs = now
                    val opRes = api.get(url, "/api/caregiver/operations")
                    if (opRes.ok) {
                        _operations.value = parseOperations(opRes.json)
                    }
                }
            } else {
                consecutiveFailures += 1
                if (consecutiveFailures >= 6) {
                    _state.update {
                        it.copy(
                            connected = false,
                            connectionError = res.message.ifBlank { "Cannot reach $url" }
                        )
                    }
                }
            }
        }
    }

    fun clearAuthFeedback() {
        _authError.value = ""
        _authSuccess.value = ""
    }

    fun clearBanner() {
        _banner.value = null
    }

    fun login(email: String, password: String) {
        _authError.value = ""
        _authSuccess.value = ""
        _busy.value = true
        viewModelScope.launch(Dispatchers.IO) {
            val body = JSONObject()
                .put("role", "caregiver")
                .put("email", email.trim())
                .put("password", password)
            val res = api.post(_serverUrl.value, "/api/auth/login", body)
            _busy.value = false
            if (!res.ok) {
                _authError.value = res.message.ifBlank { "Sign in failed." }
            } else {
                pollOnce(forceOps = true)
            }
        }
    }

    fun register(
        patientName: String,
        patientAge: Int,
        caregiverName: String,
        email: String,
        phone: String,
        pin: String,
        repeat: String
    ) {
        _authError.value = ""
        _authSuccess.value = ""
        _busy.value = true
        viewModelScope.launch(Dispatchers.IO) {
            val body = JSONObject()
                .put("role", "caregiver")
                .put("patient_name", patientName.trim())
                .put("patient_age", patientAge)
                .put("name", caregiverName.trim())
                .put("email", email.trim())
                .put("phone", phone.trim())
                .put("pin", pin)
                .put("repeat", repeat)
            val res = api.post(_serverUrl.value, "/api/auth/register", body)
            _busy.value = false
            if (!res.ok) {
                _authError.value = res.message.ifBlank { "Registration failed." }
            } else {
                pollOnce(forceOps = true)
            }
        }
    }

    fun sendForgotEmail(email: String, smtpEmail: String = "", smtpPass: String = "") {
        _authError.value = ""
        _authSuccess.value = ""
        _busy.value = true
        viewModelScope.launch(Dispatchers.IO) {
            val body = JSONObject()
                .put("email", email.trim())
                .put("smtp_email", smtpEmail.trim())
                .put("smtp_password", smtpPass.trim())
            val res = api.post(_serverUrl.value, "/api/auth/forgot", body)
            _busy.value = false
            if (!res.ok) {
                _authError.value = res.message.ifBlank { "Could not send reset email." }
            } else {
                _authSuccess.value = res.message.ifBlank { "Reset link & 6-digit code sent to email." }
            }
        }
    }

    fun resetPasswordWithCode(email: String, code: String, newPw: String, repPw: String, onDone: () -> Unit) {
        _authError.value = ""
        _authSuccess.value = ""
        _busy.value = true
        viewModelScope.launch(Dispatchers.IO) {
            val body = JSONObject()
                .put("email", email.trim())
                .put("code", code.trim())
                .put("new_password", newPw)
                .put("repeat_password", repPw)
            val res = api.post(_serverUrl.value, "/api/auth/reset", body)
            _busy.value = false
            if (!res.ok) {
                _authError.value = res.message.ifBlank { "Password reset failed." }
            } else {
                _authSuccess.value = res.message.ifBlank { "Password updated in Firebase DB!" }
                viewModelScope.launch(Dispatchers.Main) { onDone() }
            }
        }
    }

    private fun runAction(label: String, call: () -> ApiReply) {
        viewModelScope.launch(Dispatchers.IO) {
            val res = call()
            if (res.ok) {
                _banner.value = UiBanner(label, isError = false)
                pollOnce(forceOps = true)
            } else {
                _banner.value = UiBanner(res.message.ifBlank { "$label failed" }, isError = true)
            }
        }
    }

    fun ackAll() {
        AlertNotifications.silenceCurrent(getApplication())
        runAction("Alarm stopped & alerts marked read") { api.post(_serverUrl.value, "/api/ack") }
    }
    fun clearMessages() {
        AlertNotifications.silenceCurrent(getApplication())
        runAction("Cleared inbox") { api.post(_serverUrl.value, "/api/clear") }
    }
    fun sendReply(text: String) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        runAction("Reply spoken on patient device") {
            api.post(_serverUrl.value, "/api/caregiver_reply", JSONObject().put("text", clean))
        }
    }
    fun toggleDevice(dev: String) {
        val st = _state.value.devices
        val nextOn = when (dev) {
            "light1", "light" -> !st.light1
            "light2" -> !st.light2
            "fan" -> !st.fan
            else -> true
        }
        if (bleManager.state.value.connected) {
            bleManager.toggleDevice(dev, nextOn)
        }
        runAction("Updated $dev") {
            api.post(_serverUrl.value, "/api/device", JSONObject().put("device", dev).put("on", nextOn).put("by", "caregiver"))
        }
    }
    fun turnAllDevicesOff() {
        if (bleManager.state.value.connected) {
            bleManager.sendAllOff()
        }
        runAction("Turned all Smart Home appliances OFF") {
            api.post(_serverUrl.value, "/api/device", JSONObject().put("device", "all_off").put("by", "caregiver"))
        }
    }
    fun connectPcSmartHome(bleName: String) {
        val clean = bleName.trim().ifBlank { "AAC-Room" }
        runAction("Connecting Smart Home ($clean) on Patient PC") {
            api.post(_serverUrl.value, "/api/ble/connect", JSONObject().put("name", clean))
        }
    }
    fun disconnectPcSmartHome() = runAction("Disconnected Smart Home on Patient PC") {
        api.post(_serverUrl.value, "/api/ble/disconnect")
    }
    fun connectPhoneSmartHome(bleName: String) {
        val clean = bleName.trim().ifBlank { "AAC-Room" }
        bleManager.connect(clean, _state.value.devices)
    }
    fun disconnectPhoneSmartHome() {
        bleManager.disconnect()
    }
    fun toggleMode() = runAction("Changed gaze mode") { api.post(_serverUrl.value, "/api/mode") }
    fun toggleClahe() = runAction("Toggled CLAHE") { api.post(_serverUrl.value, "/api/clahe") }
    fun setDwell(sec: Float) = runAction("Updated dwell time") {
        api.post(_serverUrl.value, "/api/dwell_time", JSONObject().put("seconds", sec.toDouble()))
    }
    fun setTtsRate(rate: Int) = runAction("Updated voice speed") {
        api.post(_serverUrl.value, "/api/tts_rate", JSONObject().put("rate", rate))
    }
    fun setSmoothing(alpha: Float) = runAction("Updated pointer smoothing") {
        api.post(_serverUrl.value, "/api/smoothing", JSONObject().put("alpha", alpha.toDouble()))
    }
    fun setConfirmFrames(frames: Int) = runAction("Updated confirm frames") {
        api.post(_serverUrl.value, "/api/confirm_frames", JSONObject().put("frames", frames))
    }
    fun triggerCalibrate() = runAction("Started eye calibration on Patient screen") {
        api.post(_serverUrl.value, "/api/calibrate")
    }
    fun triggerVerifyAccuracy() = runAction("Started accuracy check on Patient screen") {
        api.post(_serverUrl.value, "/api/verify")
    }
    fun triggerRecentre() = runAction("Re-centred gaze tracking") {
        api.post(_serverUrl.value, "/api/recentre")
    }
    fun setEyeControl(enabled: Boolean) = runAction(if (enabled) "Eye control ON" else "Eye control OFF") {
        api.post(_serverUrl.value, "/api/eye_control", JSONObject().put("enabled", enabled))
    }
    fun lockPatientScreen() = runAction("Locked patient terminal") {
        api.post(_serverUrl.value, "/api/patient/lock")
    }
    fun unlockPatientScreen() = runAction("Unlocked patient terminal") {
        api.post(_serverUrl.value, "/api/patient/unlock")
    }
    fun testPcTts() = runAction("Tested PC voice output") { api.post(_serverUrl.value, "/api/test_tts") }
    fun testSiren() = runAction("Tested emergency siren") { api.post(_serverUrl.value, "/api/siren_test") }
    fun addMedication(medicine: String, dosage: String, time: String) {
        if (medicine.isBlank() || time.isBlank()) {
            _banner.value = UiBanner("Enter Medicine Name and time (AM/PM)", isError = true)
            return
        }
        runAction("Medication alarm scheduled") {
            api.post(
                _serverUrl.value,
                "/api/medications",
                JSONObject().put("medicine", medicine.trim()).put("dosage", dosage.trim()).put("time", time.trim())
            )
        }
    }
    fun updateMedication(id: String, medicine: String, dosage: String, time: String, active: Boolean) {
        if (medicine.isBlank() || time.isBlank()) {
            _banner.value = UiBanner("Medicine name and time are required", isError = true)
            return
        }
        runAction("Updated ${medicine.trim()}") {
            api.patch(
                _serverUrl.value,
                "/api/medications/$id",
                JSONObject()
                    .put("medicine", medicine.trim())
                    .put("dosage", dosage.trim())
                    .put("time", time.trim())
                    .put("active", active)
            )
        }
    }
    fun toggleMedication(id: String) = runAction("Updated medication") {
        api.patch(_serverUrl.value, "/api/medications/$id")
    }
    fun deleteMedication(id: String) = runAction("Removed medication") {
        api.delete(_serverUrl.value, "/api/medications/$id")
    }
    fun addFamilyMember(name: String, phone: String, relation: String) {
        if (name.isBlank() || phone.isBlank()) {
            _banner.value = UiBanner("Enter both family name and phone number", isError = true)
            return
        }
        runAction("Added ${name.trim()} to Patient Call List") {
            api.post(
                _serverUrl.value,
                "/api/family_members",
                JSONObject()
                    .put("name", name.trim())
                    .put("phone", phone.trim())
                    .put("relation", relation.trim().ifBlank { "Family" })
            )
        }
    }
    fun deleteFamilyMember(id: String) = runAction("Removed family contact") {
        api.delete(_serverUrl.value, "/api/family_members/$id")
    }
    fun updateFamilyMember(id: String, name: String, phone: String, relation: String, active: Boolean) {
        if (name.isBlank() || phone.isBlank()) {
            _banner.value = UiBanner("Name and phone cannot be blank", isError = true)
            return
        }
        runAction("Updated ${name.trim()}") {
            api.patch(
                _serverUrl.value,
                "/api/family_members/$id",
                JSONObject()
                    .put("name", name.trim())
                    .put("phone", phone.trim())
                    .put("relation", relation.trim().ifBlank { "Family" })
                    .put("active", active)
            )
        }
    }
    fun toggleFamilyMember(id: String, active: Boolean) = runAction(if (active) "Activated contact" else "Paused contact") {
        api.patch(_serverUrl.value, "/api/family_members/$id", JSONObject().put("active", active))
    }
    fun setCallsEnabled(enabled: Boolean) = runAction(if (enabled) "Patient calling enabled" else "Patient calling paused") {
        api.post(_serverUrl.value, "/api/caregiver/mobile_settings", JSONObject().put("calls_enabled", enabled))
    }
    fun handleCall(callId: String = "") = runAction("Marked call as handled") {
        api.post(_serverUrl.value, "/api/caregiver/calls/handle", JSONObject().put("call_id", callId))
    }
    fun clearCallHistory() = runAction("Cleared call log") {
        api.post(_serverUrl.value, "/api/caregiver/calls/clear")
    }
    fun saveCaregiverProfile(name: String, phone: String) {
        if (name.isBlank()) {
            _banner.value = UiBanner("Enter Caregiver Name", isError = true)
            return
        }
        runAction("Saved Caregiver profile to Firebase") {
            api.post(
                _serverUrl.value,
                "/api/caregiver/profile",
                JSONObject().put("name", name.trim()).put("phone", phone.trim())
            )
        }
    }
    fun saveNotificationSettings(
        caregiverPhone: String,
        ntfyTopic: String,
        ntfyEnabled: Boolean,
        callsEnabled: Boolean,
        smtpEmail: String,
        smtpPass: String,
        twilioSid: String,
        twilioToken: String,
        twilioFrom: String,
        telegramToken: String,
        telegramChatId: String,
        whatsappKey: String,
        webhookUrl: String
    ) {
        runAction("Saved notification & call channel settings") {
            val body = JSONObject()
                .put("caregiver_phone", caregiverPhone.trim())
                .put("ntfy_topic", ntfyTopic.trim())
                .put("ntfy_enabled", ntfyEnabled)
                .put("calls_enabled", callsEnabled)
                .put("smtp_email", smtpEmail.trim())
                .put("smtp_password", smtpPass.trim())
                .put("twilio_sid", twilioSid.trim())
                .put("twilio_token", twilioToken.trim())
                .put("twilio_from", twilioFrom.trim())
                .put("telegram_token", telegramToken.trim())
                .put("telegram_chat_id", telegramChatId.trim())
                .put("whatsapp_apikey", whatsappKey.trim())
                .put("notify_url", webhookUrl.trim())
            api.post(_serverUrl.value, "/api/caregiver/mobile_settings", body)
        }
    }
    fun changePassword(currentPin: String, newPin: String, repeatPin: String, onDone: () -> Unit) {
        if (newPin.length < 4) {
            _banner.value = UiBanner("Password must be at least 4 characters", isError = true)
            return
        }
        if (newPin != repeatPin) {
            _banner.value = UiBanner("New passwords do not match", isError = true)
            return
        }
        viewModelScope.launch(Dispatchers.IO) {
            _busy.value = true
            val res = api.post(
                _serverUrl.value,
                "/api/pin/change",
                JSONObject()
                    .put("current_pin", currentPin)
                    .put("new_pin", newPin)
                    .put("repeat_pin", repeatPin)
            )
            _busy.value = false
            if (res.ok) {
                _banner.value = UiBanner("Password updated in Firebase DB!", isError = false)
                viewModelScope.launch(Dispatchers.Main) { onDone() }
            } else {
                _banner.value = UiBanner(res.message.ifBlank { "Password change failed" }, isError = true)
            }
        }
    }
    fun savePatientProfile(name: String, age: Int, language: String) {
        if (name.isBlank()) return
        runAction("Saved 1:1 Patient profile to Firebase") {
            api.post(
                _serverUrl.value,
                "/api/patient/profile",
                JSONObject().put("name", name.trim()).put("age", age).put("language", language.trim().ifBlank { "English" })
            )
        }
    }
    fun testMobileAlerts() {
        viewModelScope.launch(Dispatchers.IO) {
            _busy.value = true
            val res = api.post(_serverUrl.value, "/api/caregiver/test_mobile")
            _busy.value = false
            if (res.ok) {
                val resultsObj = res.json.optJSONObject("results")?.toString() ?: "Sent!"
                _banner.value = UiBanner("Push / Email alert test: $resultsObj", isError = false)
                pollOnce(forceOps = false)
            } else {
                _banner.value = UiBanner(res.message.ifBlank { "Mobile alert test failed" }, isError = true)
            }
        }
    }
    fun lockConsole() {
        syncBackgroundMonitor(false)
        viewModelScope.launch(Dispatchers.IO) {
            api.post(_serverUrl.value, "/api/pin/lock")
            _operations.value = emptyList()
            pollOnce(forceOps = false)
        }
    }

    override fun onCleared() {
        pollJob?.cancel()
        bleManager.disconnect()
        tts?.stop()
        tts?.shutdown()
        super.onCleared()
    }
}
