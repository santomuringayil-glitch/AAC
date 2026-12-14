package com.etaac.caregiver

import org.json.JSONArray
import org.json.JSONObject

data class CaregiverInfo(
    val caregiverId: String = "caregiver_1",
    val name: String = "Caregiver",
    val email: String = "",
    val phone: String = "",
    val patientId: String = "patient_1",
    val patientName: String = "Patient",
    val hasPassword: Boolean = true
)

data class RoomDevices(
    val light1: Boolean = false,
    val light2: Boolean = false,
    val fan: Boolean = false
)

data class AacMessage(
    val id: Long = 0L,
    val ts: Double = 0.0,
    val text: String = "",
    val urgent: Boolean = false,
    val call: Boolean = false,
    val read: Boolean = false,
    val via: String = "eyes",
    val category: String = "",
    val fbNotif: Boolean = false
) {
    val isMedication: Boolean
        get() = category.equals("Medication", ignoreCase = true) ||
            via.equals("schedule", ignoreCase = true) ||
            text.startsWith("Medicine time:", ignoreCase = true)
}

data class MedicationItem(
    val id: String = "",
    val medicine: String = "",
    val dosage: String = "",
    val times: List<String> = emptyList(),
    val active: Boolean = true
)

data class FamilyMember(
    val id: String = "",
    val name: String = "",
    val relation: String = "Family",
    val phone: String = "",
    val active: Boolean = true
)

data class CallRecord(
    val id: String = "",
    val ts: Double = 0.0,
    val time: String = "",
    val targetName: String = "",
    val targetPhone: String = "",
    val relation: String = "Family",
    val via: String = "eyes",
    val state: String = "",
    val ok: Boolean = true,
    val sid: String = "",
    val message: String = "",
    val handled: Boolean = false
)

data class PatientOperation(
    val opId: String = "",
    val operationType: String = "",
    val detail: String = "",
    val source: String = "eyes",
    val timestamp: Long = 0L,
    val urgent: Boolean = false,
    val category: String = "",
    val appliance: String = "",
    val command: String = ""
)

data class ActiveAlert(
    val urgent: Boolean = false,
    val isMedication: Boolean = false,
    val category: String = "",
    val time: String = "",
    val text: String = "",
    val count: Int = 0
)

data class AacState(
    val connected: Boolean = false,
    val connectionError: String = "",
    val setupDone: Boolean = true,
    val patientId: String = "patient_1",
    val patientName: String = "Patient",
    val patientAge: Int = 0,
    val patientLanguage: String = "English",
    val caregiver: CaregiverInfo = CaregiverInfo(),
    val caregiverPhone: String = "",
    val familyPhone: String = "",
    val fbConnected: Boolean = false,
    val fbStatus: String = "Connecting...",
    val fbNotifCount: Int = 0,
    val fbOpsCount: Int = 0,
    val smtpConfigured: Boolean = false,
    val cgUnlocked: Boolean = false,
    val pinSet: Boolean = true,
    val eyeStatus: String = "Waiting",
    val calibrated: Boolean = false,
    val calErrorPct: Double? = null,
    val mode: String = "pointer",
    val dwellSec: Float = 2.0f,
    val ttsRate: Int = 0,
    val smoothAlpha: Float = 0.12f,
    val confirmFrames: Int = 6,
    val clahe: Boolean = true,
    val spoken: String = "-",
    val lastUpdateStr: String = "-",
    val ntfyUrl: String = "",
    val ntfyTopic: String = "",
    val ntfyEnabled: Boolean = true,
    val mobileUrl: String = "",
    val callsEnabled: Boolean = true,
    val twilioConfigured: Boolean = false,
    val twilioFrom: String = "",
    val twilioSidHint: String = "",
    val smtpEmail: String = "",
    val telegramConfigured: Boolean = false,
    val whatsappConfigured: Boolean = false,
    val webhookConfigured: Boolean = false,
    val eyeControl: Boolean = true,
    val patientUnlocked: Boolean = false,
    val showCursor: Boolean = false,
    val bleStatus: String = "Checking...",
    val bleConnected: Boolean = false,
    val bleName: String = "AAC-Room",
    val bleEnabled: Boolean = true,
    val devices: RoomDevices = RoomDevices(),
    val messages: List<AacMessage> = emptyList(),
    val medications: List<MedicationItem> = emptyList(),
    val familyMembers: List<FamilyMember> = emptyList(),
    val callStatus: CallRecord? = null,
    val callHistory: List<CallRecord> = emptyList(),
    val tempEmail: String = "temp@etaac.app",
    val tempPassword: String = "temp1234",
    val unreadUrgent: Int = 0,
    val medicationAlarmActive: Boolean = false,
    val pushStatus: Map<String, String> = emptyMap(),
    val alert: ActiveAlert? = null
) {
    companion object {
        fun fromJson(j: JSONObject): AacState {
            val cgJson = j.optJSONObject("caregiver") ?: JSONObject()
            val devJson = j.optJSONObject("devices") ?: JSONObject()
            val msgsArr = j.optJSONArray("messages") ?: JSONArray()
            val medsArr = j.optJSONArray("medications") ?: JSONArray()
            val famArr = j.optJSONArray("family_members") ?: JSONArray()
            val callHistArr = j.optJSONArray("call_history") ?: JSONArray()
            val callStatusJson = j.optJSONObject("call_status")
            val tempJson = j.optJSONObject("temp_credentials") ?: JSONObject()
            val pushJson = j.optJSONObject("push_status") ?: JSONObject()
            val alertJson = j.optJSONObject("alert")

            val msgs = buildList {
                for (i in msgsArr.length() - 1 downTo 0) {
                    val m = msgsArr.optJSONObject(i) ?: continue
                    val txt = m.optString("text", "")
                    val isCall = m.optBoolean("call", false) || txt.contains("call", ignoreCase = true)
                    add(
                        AacMessage(
                            id = m.optLong("id", 0L),
                            ts = m.optDouble("ts", 0.0),
                            text = txt,
                            urgent = m.optBoolean("urgent", false),
                            call = isCall,
                            read = m.optBoolean("read", false),
                            via = m.optString("via", "eyes"),
                            category = m.optString("category", ""),
                            fbNotif = m.optBoolean("fb_notif", false)
                        )
                    )
                }
            }

            val meds = buildList {
                for (i in 0 until medsArr.length()) {
                    val m = medsArr.optJSONObject(i) ?: continue
                    val timesArr = m.optJSONArray("times") ?: JSONArray()
                    val times = buildList {
                        for (t in 0 until timesArr.length()) {
                            add(timesArr.optString(t, ""))
                        }
                    }.filter { it.isNotBlank() }
                    add(
                        MedicationItem(
                            id = m.optString("id", ""),
                            medicine = m.optString("medicine", m.optString("med_name", "")),
                            dosage = m.optString("dosage", ""),
                            times = times,
                            active = m.optBoolean("active", true)
                        )
                    )
                }
            }

            val fams = buildList {
                for (i in 0 until famArr.length()) {
                    val f = famArr.optJSONObject(i) ?: continue
                    val nm = f.optString("name", "").trim()
                    val ph = f.optString("phone", "").trim()
                    if (nm.isNotEmpty() && ph.isNotEmpty()) {
                        add(
                            FamilyMember(
                                id = f.optString("id", f.optString("member_id", "")),
                                name = nm,
                                relation = f.optString("relation", "Family").ifBlank { "Family" },
                                phone = ph,
                                active = f.optBoolean("active", true)
                            )
                        )
                    }
                }
            }

            fun parseCallRecord(c: JSONObject): CallRecord = CallRecord(
                id = c.optString("id", ""),
                ts = c.optDouble("ts", 0.0),
                time = c.optString("time", ""),
                targetName = c.optString("target_name", "Family"),
                targetPhone = c.optString("target_phone", ""),
                relation = c.optString("relation", "Family"),
                via = c.optString("via", "eyes"),
                state = c.optString("state", ""),
                ok = c.optBoolean("ok", true),
                sid = c.optString("sid", ""),
                message = c.optString("message", ""),
                handled = c.optBoolean("handled", false) || c.optBoolean("ack", false)
            )

            val callsList = buildList {
                for (i in 0 until callHistArr.length()) {
                    val c = callHistArr.optJSONObject(i) ?: continue
                    add(parseCallRecord(c))
                }
            }

            val pushMap = linkedMapOf<String, String>()
            val keys = pushJson.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                pushMap[k] = pushJson.optString(k, "")
            }

            val errVal = if (j.isNull("cal_error_pct")) null else j.optDouble("cal_error_pct")

            return AacState(
                connected = true,
                connectionError = "",
                setupDone = j.optBoolean("setup_done", true),
                patientId = j.optString("patient_id", "patient_1"),
                patientName = j.optString("patient_name", "Patient"),
                patientAge = j.optInt("patient_age", 0),
                patientLanguage = j.optString("patient_language", "English"),
                caregiver = CaregiverInfo(
                    caregiverId = cgJson.optString("caregiver_id", "caregiver_1"),
                    name = cgJson.optString("name", "Caregiver"),
                    email = cgJson.optString("email", ""),
                    phone = cgJson.optString("phone", ""),
                    patientId = cgJson.optString("patient_id", "patient_1"),
                    patientName = cgJson.optString("patient_name", j.optString("patient_name", "Patient")),
                    hasPassword = cgJson.optBoolean("has_password", true)
                ),
                caregiverPhone = j.optString("caregiver_phone", ""),
                familyPhone = j.optString("family_phone", ""),
                fbConnected = j.optBoolean("fb_connected", false),
                fbStatus = j.optString("fb_status", "Offline"),
                fbNotifCount = j.optInt("fb_notif_count", 0),
                fbOpsCount = j.optInt("fb_ops_count", 0),
                smtpConfigured = j.optBoolean("smtp_configured", false),
                cgUnlocked = j.optBoolean("cg_unlocked", false),
                pinSet = j.optBoolean("pin_set", true),
                eyeStatus = j.optString("eye_status", "Waiting"),
                calibrated = j.optBoolean("calibrated", false),
                calErrorPct = errVal,
                mode = j.optString("mode", "pointer"),
                dwellSec = j.optDouble("dwell_sec", 2.0).toFloat(),
                ttsRate = j.optInt("tts_rate", 0),
                smoothAlpha = j.optDouble("smooth_alpha", 0.12).toFloat(),
                confirmFrames = j.optInt("confirm_frames", 6),
                clahe = j.optBoolean("clahe", true),
                spoken = j.optString("spoken", "-"),
                lastUpdateStr = j.optString("last_update_str", "-"),
                ntfyUrl = j.optString("ntfy_url", ""),
                ntfyTopic = j.optString("ntfy_topic", ""),
                ntfyEnabled = j.optBoolean("ntfy_enabled", true),
                mobileUrl = j.optString("mobile_url", ""),
                callsEnabled = j.optBoolean("calls_enabled", true),
                twilioConfigured = j.optBoolean("twilio_configured", false),
                twilioFrom = j.optString("twilio_from", ""),
                twilioSidHint = j.optString("twilio_sid_hint", ""),
                smtpEmail = j.optString("smtp_email", ""),
                telegramConfigured = j.optBoolean("telegram_configured", false),
                whatsappConfigured = j.optBoolean("whatsapp_configured", false),
                webhookConfigured = j.optBoolean("webhook_configured", false),
                eyeControl = j.optBoolean("eye_control", true),
                patientUnlocked = j.optBoolean("patient_unlocked", false),
                showCursor = j.optBoolean("show_cursor", false),
                bleStatus = j.optString("ble_status", "Checking..."),
                bleConnected = j.optBoolean("ble_connected", false),
                bleName = j.optString("ble_name", "AAC-Room"),
                bleEnabled = j.optBoolean("ble_enabled", true),
                devices = RoomDevices(
                    light1 = devJson.optBoolean("light1", false),
                    light2 = devJson.optBoolean("light2", false),
                    fan = devJson.optBoolean("fan", false)
                ),
                messages = msgs,
                medications = meds,
                familyMembers = fams,
                callStatus = callStatusJson?.let { parseCallRecord(it) },
                callHistory = callsList,
                tempEmail = tempJson.optString("email", "temp@etaac.app"),
                tempPassword = tempJson.optString("password", "temp1234"),
                unreadUrgent = j.optInt("unread_urgent", 0),
                medicationAlarmActive = j.optBoolean("medication_alarm", false),
                pushStatus = pushMap,
                alert = alertJson?.let {
                    ActiveAlert(
                        urgent = it.optBoolean("urgent", false),
                        isMedication = it.optBoolean("medication_alarm", false),
                        category = it.optString("category", ""),
                        time = it.optString("time", ""),
                        text = it.optString("text", ""),
                        count = it.optInt("count", 0)
                    )
                }
            )
        }
    }
}

fun parseOperations(j: JSONObject): List<PatientOperation> {
    val arr = j.optJSONArray("operations") ?: return emptyList()
    return buildList {
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            add(
                PatientOperation(
                    opId = o.optString("op_id", ""),
                    operationType = o.optString("operation_type", ""),
                    detail = o.optString("detail", ""),
                    source = o.optString("source", "eyes"),
                    timestamp = o.optLong("timestamp", 0L),
                    urgent = o.optBoolean("urgent", false),
                    category = o.optString("category", ""),
                    appliance = o.optString("appliance", ""),
                    command = o.optString("command", "")
                )
            )
        }
    }
}

data class ApiReply(
    val ok: Boolean,
    val message: String = "",
    val json: JSONObject = JSONObject()
)
