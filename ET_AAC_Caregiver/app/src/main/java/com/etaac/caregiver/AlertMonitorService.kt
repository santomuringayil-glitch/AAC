package com.etaac.caregiver

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.media.ToneGenerator
import android.os.Build
import android.os.IBinder
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import kotlinx.coroutines.*

object AlertNotifications {
    const val CHANNEL_ALERTS = "aac_alerts"
    const val CHANNEL_ALARMS = "aac_alarms"
    const val CHANNEL_MONITOR = "aac_monitor"
    const val PREFS_NAME = "et_aac_caregiver"
    const val KEY_LAST_MSG_ID = "last_seen_msg_id"
    const val KEY_LAST_MSG_TS = "last_seen_msg_ts"
    const val KEY_CURSOR_INIT = "notif_cursor_initialized"
    const val KEY_BG_MONITOR = "bg_monitor_enabled"
    const val MONITOR_NOTIF_ID = 9001
    const val ALARM_NOTIF_ID = 9002
    const val ACTION_ACK_ALARM = "com.etaac.caregiver.ACTION_ACK_ALARM"
    private val notifyLock = Any()
    private val alarmLock = Any()
    private val alarmScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var alarmLoopJob: Job? = null
    private var alarmPlayer: MediaPlayer? = null
    @Volatile
    private var currentAlarmKey: String = ""
    @Volatile
    private var silencedAlarmKey: String = ""

    fun shouldNotifyAndMark(context: Context, newest: AacMessage?, allMessages: List<AacMessage>): Boolean {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        synchronized(notifyLock) {
            val initialized = prefs.getBoolean(KEY_CURSOR_INIT, false)
            if (!initialized) {
                val initId = newest?.id ?: 0L
                val initTs = newest?.ts ?: 0.0
                prefs.edit()
                    .putBoolean(KEY_CURSOR_INIT, true)
                    .putLong(KEY_LAST_MSG_ID, initId)
                    .putLong(KEY_LAST_MSG_TS, initTs.toRawBits())
                    .apply()
                return false
            }
            if (newest == null) return false
            val lastId = prefs.getLong(KEY_LAST_MSG_ID, 0L)
            val lastTs = Double.fromBits(prefs.getLong(KEY_LAST_MSG_TS, 0.0.toRawBits()))
            val idAdvanced = newest.id > lastId
            val newerTimestamp = newest.ts > lastTs + 0.001
            if (idAdvanced || newerTimestamp) {
                prefs.edit()
                    .putLong(KEY_LAST_MSG_ID, maxOf(lastId, newest.id))
                    .putLong(KEY_LAST_MSG_TS, maxOf(lastTs, newest.ts).toRawBits())
                    .apply()
                return true
            }
            return false
        }
    }

    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            val alertsCh = NotificationChannel(
                CHANNEL_ALERTS,
                "ET AAC Caregiver Alerts",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Patient selections, Call Family requests, and Emergency SOS alerts"
                enableVibration(true)
            }
            val alarmUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
            val alarmAudioAttr = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
            val alarmsCh = NotificationChannel(
                CHANNEL_ALARMS,
                "Medication & Emergency Alarms",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Loud continuous alarm when medication time or SOS emergency occurs"
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 600, 300, 600)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                if (alarmUri != null) setSound(alarmUri, alarmAudioAttr)
            }
            val monCh = NotificationChannel(
                CHANNEL_MONITOR,
                "Background Patient Monitor",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Keeps caregiver phone listening for patient alerts in the background"
            }
            nm.createNotificationChannel(alertsCh)
            nm.createNotificationChannel(alarmsCh)
            nm.createNotificationChannel(monCh)
        }
    }

    fun playAlertSoundAndVibrate(context: Context, urgent: Boolean) {
        runCatching {
            val tg = ToneGenerator(AudioManager.STREAM_NOTIFICATION, if (urgent) 95 else 75)
            tg.startTone(
                if (urgent) ToneGenerator.TONE_CDMA_EMERGENCY_RINGBACK else ToneGenerator.TONE_PROP_ACK,
                if (urgent) 700 else 280
            )
        }
        runCatching {
            val pattern = if (urgent) longArrayOf(0, 350, 120, 350, 120, 450) else longArrayOf(0, 220)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val vm = context.getSystemService(VibratorManager::class.java)
                vm?.defaultVibrator?.vibrate(VibrationEffect.createWaveform(pattern, -1))
            } else {
                @Suppress("DEPRECATION")
                val v = context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    v?.vibrate(VibrationEffect.createWaveform(pattern, -1))
                } else {
                    @Suppress("DEPRECATION")
                    v?.vibrate(pattern, -1)
                }
            }
        }
    }

    fun postMessageNotification(context: Context, msg: AacMessage, patientName: String) {
        runCatching {
            ensureChannels(context)
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            val title = when {
                msg.isMedication -> "⏰ MEDICATION ALARM — $patientName"
                msg.urgent -> "EMERGENCY SOS — $patientName"
                msg.call -> "CALL REQUEST — $patientName"
                else -> "Message from $patientName"
            }
            val openIntent = Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            }
            val notifKey = (msg.id * 31L + (msg.ts * 1000.0).toLong()).toInt()
                .let { if (it == 0 || it == MONITOR_NOTIF_ID) 10001 else it }
            val pi = PendingIntent.getActivity(
                context,
                notifKey,
                openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val soundUri = RingtoneManager.getDefaultUri(
                if (msg.urgent) RingtoneManager.TYPE_ALARM else RingtoneManager.TYPE_NOTIFICATION
            )
            val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(context, CHANNEL_ALERTS)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context).setSound(soundUri)
            }
            val notif = builder
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(msg.text)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build()
            nm.notify(notifKey, notif)
        }
    }

    private fun startAlarmPlayerAndVibrate(context: Context) {
        val appCtx = context.applicationContext
        var playerStarted = false
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        if (uri != null) {
            runCatching {
                val mp = MediaPlayer()
                mp.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                mp.setDataSource(appCtx, uri)
                mp.isLooping = true
                mp.prepare()
                mp.start()
                alarmPlayer = mp
                playerStarted = true
            }
        }
        alarmLoopJob?.cancel()
        alarmLoopJob = alarmScope.launch {
            val startMs = System.currentTimeMillis()
            while (isActive && System.currentTimeMillis() - startMs < 180_000L) {
                if (!playerStarted) {
                    runCatching {
                        val tg = ToneGenerator(AudioManager.STREAM_ALARM, 100)
                        tg.startTone(ToneGenerator.TONE_CDMA_EMERGENCY_RINGBACK, 900)
                        delay(1000L)
                        tg.release()
                    }
                }
                runCatching {
                    val pattern = longArrayOf(0, 600, 300, 600)
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                        val vm = appCtx.getSystemService(VibratorManager::class.java)
                        vm?.defaultVibrator?.vibrate(VibrationEffect.createWaveform(pattern, -1))
                    } else {
                        @Suppress("DEPRECATION")
                        val v = appCtx.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                            v?.vibrate(VibrationEffect.createWaveform(pattern, -1))
                        } else {
                            @Suppress("DEPRECATION")
                            v?.vibrate(pattern, -1)
                        }
                    }
                }
                delay(2200L)
            }
        }
    }

    private fun postOngoingAlarmNotification(context: Context, title: String, text: String) {
        runCatching {
            ensureChannels(context)
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            val openIntent = Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            }
            val openPi = PendingIntent.getActivity(
                context, ALARM_NOTIF_ID, openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val ackIntent = Intent(context, AlertMonitorService::class.java).apply {
                action = ACTION_ACK_ALARM
            }
            val ackPi = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                PendingIntent.getForegroundService(
                    context, ALARM_NOTIF_ID + 1, ackIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
            } else {
                PendingIntent.getService(
                    context, ALARM_NOTIF_ID + 1, ackIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
            }
            val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(context, CHANNEL_ALARMS)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context)
            }
            val notif = builder
                .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text))
                .setCategory(Notification.CATEGORY_ALARM)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setContentIntent(openPi)
                .setOngoing(true)
                .setAutoCancel(false)
                .addAction(
                    Notification.Action.Builder(
                        null,
                        "STOP ALARM & ACK",
                        ackPi
                    ).build()
                )
                .build()
            nm.notify(ALARM_NOTIF_ID, notif)
        }
    }

    fun syncAlarmState(context: Context, state: AacState) {
        val activeAlarm = state.unreadUrgent > 0 || state.medicationAlarmActive || (state.alert?.urgent == true)
        if (!activeAlarm) {
            silencedAlarmKey = ""
            stopAlarm(context)
            return
        }
        val activeMsg = state.messages.firstOrNull { !it.read && (it.urgent || it.isMedication) }
            ?: state.messages.firstOrNull { it.urgent || it.isMedication }
        val key = if (activeMsg != null) {
            "${activeMsg.id}_${activeMsg.ts}"
        } else {
            "${state.alert?.time}_${state.alert?.text}"
        }
        if (key == silencedAlarmKey) {
            return
        }
        val isMed = activeMsg?.isMedication == true ||
            state.medicationAlarmActive ||
            (state.alert?.isMedication == true) ||
            (state.alert?.text?.startsWith("Medicine time:", ignoreCase = true) == true)
        val title = if (isMed) {
            "⏰ MEDICATION ALARM — ${state.patientName}"
        } else {
            "🚨 EMERGENCY SOS — ${state.patientName}"
        }
        val body = activeMsg?.text ?: state.alert?.text ?: "Attention required"
        synchronized(alarmLock) {
            if (currentAlarmKey != key) {
                currentAlarmKey = key
                startAlarmPlayerAndVibrate(context)
                postOngoingAlarmNotification(context, title, body)
            }
        }
    }

    fun silenceCurrent(context: Context) {
        synchronized(alarmLock) {
            if (currentAlarmKey.isNotEmpty()) {
                silencedAlarmKey = currentAlarmKey
            }
        }
        stopAlarm(context)
    }

    fun stopAlarm(context: Context) {
        synchronized(alarmLock) {
            currentAlarmKey = ""
            alarmLoopJob?.cancel()
            alarmLoopJob = null
            runCatching { alarmPlayer?.stop() }
            runCatching { alarmPlayer?.release() }
            alarmPlayer = null
        }
        runCatching {
            val nm = context.getSystemService(NotificationManager::class.java)
            nm?.cancel(ALARM_NOTIF_ID)
        }
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                context.getSystemService(VibratorManager::class.java)?.defaultVibrator?.cancel()
            } else {
                @Suppress("DEPRECATION")
                (context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator)?.cancel()
            }
        }
    }
}

class AlertMonitorService : Service() {
    companion object {
        @Volatile
        var isRunning: Boolean = false
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val api = AacApiClient()
    private var loopJob: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        AlertNotifications.ensureChannels(this)
        val openIntent = Intent(this, MainActivity::class.java).apply {
            this.flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }
        val pi = PendingIntent.getActivity(
            this, 0, openIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, AlertNotifications.CHANNEL_MONITOR)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val fgNotif = builder
            .setSmallIcon(android.R.drawable.ic_popup_sync)
            .setContentTitle("ET AAC Caregiver Monitor")
            .setContentText("Listening for patient alerts & calls in background")
            .setContentIntent(pi)
            .setOngoing(true)
            .build()
        startForeground(AlertNotifications.MONITOR_NOTIF_ID, fgNotif)
        isRunning = true
        if (intent?.action == AlertNotifications.ACTION_ACK_ALARM) {
            AlertNotifications.silenceCurrent(this)
            val prefs = getSharedPreferences(AlertNotifications.PREFS_NAME, Context.MODE_PRIVATE)
            val serverUrl = prefs.getString("server_url", null) ?: "http://192.168.1.4:5000"
            scope.launch {
                runCatching { api.post(serverUrl, "/api/ack") }
            }
        }
        startLoop()
        return START_STICKY
    }

    private fun startLoop() {
        if (loopJob?.isActive == true) return
        val prefs = getSharedPreferences(AlertNotifications.PREFS_NAME, Context.MODE_PRIVATE)
        loopJob = scope.launch {
            while (isActive) {
                runCatching {
                    val serverUrl = prefs.getString("server_url", null) ?: "http://192.168.1.4:5000"
                    val res = api.get(serverUrl, "/api/state")
                    if (res.ok && res.json.length() > 0) {
                        val parsed = AacState.fromJson(res.json)
                        if (parsed.cgUnlocked) {
                            AlertNotifications.syncAlarmState(this@AlertMonitorService, parsed)
                            val newest = parsed.messages.firstOrNull()
                            if (AlertNotifications.shouldNotifyAndMark(this@AlertMonitorService, newest, parsed.messages)) {
                                AlertNotifications.playAlertSoundAndVibrate(this@AlertMonitorService, newest!!.urgent)
                                AlertNotifications.postMessageNotification(
                                    this@AlertMonitorService, newest, parsed.patientName
                                )
                            }
                        } else {
                            AlertNotifications.stopAlarm(this@AlertMonitorService)
                        }
                    }
                }
                delay(1000L)
            }
        }
    }

    override fun onDestroy() {
        isRunning = false
        AlertNotifications.stopAlarm(this)
        loopJob?.cancel()
        scope.cancel()
        super.onDestroy()
    }
}
