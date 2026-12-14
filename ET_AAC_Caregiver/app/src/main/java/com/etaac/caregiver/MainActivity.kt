package com.etaac.caregiver

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.VolumeOff
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val NavyAccent = Color(0xFF275D8F)
private val SoftBlueBg = Color(0xFFEEF5FA)
private val PageBg = Color(0xFFF4F6F7)
private val InkColor = Color(0xFF1F2933)
private val MutedColor = Color(0xFF687585)
private val LineColor = Color(0xFFDCE2E8)
private val GreenOk = Color(0xFF1B5E20)
private val GreenSoft = Color(0xFFE8F5E9)
private val UrgentRed = Color(0xFFC62828)
private val UrgentSoft = Color(0xFFFDF0F0)
private val WarnOrange = Color(0xFFE07B00)
private val WarnSoft = Color(0xFFFFF4E0)

@OptIn(ExperimentalFoundationApi::class)
private fun Modifier.bringIntoViewOnFocus(): Modifier = composed {
    val requester = remember { BringIntoViewRequester() }
    val density = LocalDensity.current
    val focusManager = LocalFocusManager.current
    var isFocused by remember { mutableStateOf(false) }
    var wasImeOpen by remember { mutableStateOf(false) }
    var fieldSize by remember { mutableStateOf(Size.Zero) }
    val imeBottom = WindowInsets.ime.getBottom(density)
    val extraBottomPx = with(density) { 48.dp.toPx() }
    LaunchedEffect(isFocused, imeBottom) {
        val imeOpen = imeBottom > 0
        if (imeOpen) {
            wasImeOpen = true
        } else if (wasImeOpen) {
            wasImeOpen = false
            if (isFocused) {
                focusManager.clearFocus()
            }
        }
        if (isFocused && imeOpen) {
            delay(140)
            val rect = if (fieldSize.width > 0f && fieldSize.height > 0f) {
                Rect(0f, 0f, fieldSize.width, fieldSize.height + extraBottomPx)
            } else {
                null
            }
            requester.bringIntoView(rect)
        }
    }
    this
        .onGloballyPositioned {
            fieldSize = Size(it.size.width.toFloat(), it.size.height.toFloat())
        }
        .bringIntoViewRequester(requester)
        .onFocusChanged { isFocused = it.isFocused }
}

class MainActivity : ComponentActivity() {
    private val notifLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        @Suppress("DEPRECATION")
        window.statusBarColor = android.graphics.Color.parseColor("#1F4B73")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        setContent {
            MaterialTheme(
                colorScheme = lightColorScheme(
                    primary = NavyAccent,
                    onPrimary = Color.White,
                    background = PageBg,
                    surface = Color.White,
                    onSurface = InkColor
                )
            ) {
                CaregiverAppRoot()
            }
        }
    }
}

@Composable
fun CaregiverAppRoot(vm: CaregiverViewModel = viewModel()) {
    val state by vm.state.collectAsStateWithLifecycle()
    val ops by vm.operations.collectAsStateWithLifecycle()
    val serverUrl by vm.serverUrl.collectAsStateWithLifecycle()
    val voiceOn by vm.voiceEnabled.collectAsStateWithLifecycle()
    val bgMonitorOn by vm.bgMonitorEnabled.collectAsStateWithLifecycle()
    val phoneBle by vm.phoneBleState.collectAsStateWithLifecycle()
    val authErr by vm.authError.collectAsStateWithLifecycle()
    val authOk by vm.authSuccess.collectAsStateWithLifecycle()
    val busy by vm.busy.collectAsStateWithLifecycle()
    val banner by vm.banner.collectAsStateWithLifecycle()

    if (!state.cgUnlocked) {
        AuthGateContent(
            state = state,
            serverUrl = serverUrl,
            authError = authErr,
            authSuccess = authOk,
            busy = busy,
            onServerUrlSave = vm::setServerUrl,
            onTabSwitch = vm::clearAuthFeedback,
            onLogin = vm::login,
            onRegister = vm::register,
            onForgot = vm::sendForgotEmail,
            onResetCode = vm::resetPasswordWithCode
        )
    } else {
        CaregiverDashboardContent(
            state = state,
            operations = ops,
            phoneBle = phoneBle,
            serverUrl = serverUrl,
            voiceEnabled = voiceOn,
            bgMonitorOn = bgMonitorOn,
            busy = busy,
            banner = banner,
            onDismissBanner = vm::clearBanner,
            onToggleVoice = vm::toggleVoice,
            onToggleBgMonitor = vm::setBgMonitorEnabled,
            onLock = vm::lockConsole,
            onAckAll = vm::ackAll,
            onClearMessages = vm::clearMessages,
            onSpeakLast = { vm.speakOut(state.spoken) },
            onSendReply = vm::sendReply,
            onRefreshOps = { vm.pollOnce(forceOps = true) },
            onAddFamily = vm::addFamilyMember,
            onUpdateFamily = vm::updateFamilyMember,
            onToggleFamily = vm::toggleFamilyMember,
            onDeleteFamily = vm::deleteFamilyMember,
            onSetCallsEnabled = vm::setCallsEnabled,
            onHandleCall = vm::handleCall,
            onClearCalls = vm::clearCallHistory,
            onToggleDevice = vm::toggleDevice,
            onTurnAllDevicesOff = vm::turnAllDevicesOff,
            onConnectPcSmartHome = vm::connectPcSmartHome,
            onDisconnectPcSmartHome = vm::disconnectPcSmartHome,
            onConnectPhoneSmartHome = vm::connectPhoneSmartHome,
            onDisconnectPhoneSmartHome = vm::disconnectPhoneSmartHome,
            onToggleMode = vm::toggleMode,
            onToggleEyeControl = vm::setEyeControl,
            onSetDwell = vm::setDwell,
            onSetTtsRate = vm::setTtsRate,
            onSetSmoothing = vm::setSmoothing,
            onSetConfirmFrames = vm::setConfirmFrames,
            onToggleClahe = vm::toggleClahe,
            onCalibrate = vm::triggerCalibrate,
            onVerifyAccuracy = vm::triggerVerifyAccuracy,
            onRecentre = vm::triggerRecentre,
            onLockPatient = vm::lockPatientScreen,
            onUnlockPatient = vm::unlockPatientScreen,
            onTestPcTts = vm::testPcTts,
            onTestSiren = vm::testSiren,
            onAddMed = vm::addMedication,
            onUpdateMed = vm::updateMedication,
            onToggleMed = vm::toggleMedication,
            onDeleteMed = vm::deleteMedication,
            onSaveProfile = vm::savePatientProfile,
            onSaveCaregiverProfile = vm::saveCaregiverProfile,
            onSaveNotificationSettings = vm::saveNotificationSettings,
            onChangePassword = vm::changePassword,
            onTestMobileAlerts = vm::testMobileAlerts,
            onServerUrlSave = vm::setServerUrl
        )
    }
}

@Composable
fun AuthGateContent(
    state: AacState,
    serverUrl: String,
    authError: String,
    authSuccess: String,
    busy: Boolean,
    onServerUrlSave: (String) -> Unit,
    onTabSwitch: () -> Unit,
    onLogin: (String, String) -> Unit,
    onRegister: (String, Int, String, String, String, String, String) -> Unit,
    onForgot: (String, String, String) -> Unit,
    onResetCode: (String, String, String, String, () -> Unit) -> Unit
) {
    var tab by remember { mutableIntStateOf(0) } // 0 = Sign In, 1 = New Registration, 2 = Forgot Password
    var showServerBox by remember { mutableStateOf(false) }
    var urlInput by remember(serverUrl) { mutableStateOf(serverUrl) }

    var loginEmail by remember { mutableStateOf(state.caregiver.email.ifBlank { "g69391088@gmail.com" }) }
    var loginPass by remember { mutableStateOf("") }

    var regPatName by remember { mutableStateOf("") }
    var regPatAge by remember { mutableStateOf("25") }
    var regCgName by remember { mutableStateOf("") }
    var regEmail by remember { mutableStateOf("") }
    var regPhone by remember { mutableStateOf("") }
    var regPin by remember { mutableStateOf("") }
    var regRep by remember { mutableStateOf("") }

    var fgEmail by remember { mutableStateOf(state.caregiver.email.ifBlank { "g69391088@gmail.com" }) }
    var fgSmtpEmail by remember { mutableStateOf("") }
    var fgSmtpPass by remember { mutableStateOf("") }
    var fgCode by remember { mutableStateOf("") }
    var fgNewPw by remember { mutableStateOf("") }
    var fgRepPw by remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(PageBg)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Spacer(Modifier.height(12.dp))
        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            colors = CardDefaults.cardColors(containerColor = Color.White),
            elevation = CardDefaults.cardElevation(defaultElevation = 3.dp)
        ) {
            Column(modifier = Modifier.padding(18.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Image(
                            painter = painterResource(id = R.drawable.app_thumbnail),
                            contentDescription = "ET AAC Caregiver",
                            modifier = Modifier.size(34.dp).clip(RoundedCornerShape(8.dp))
                        )
                        Text("ET AAC CAREGIVER", fontSize = 12.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                    }
                    TextButton(onClick = { showServerBox = !showServerBox }) {
                        Icon(Icons.Default.Settings, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Server IP", fontSize = 12.sp)
                    }
                }

                val badgeBg = if (state.fbConnected) GreenSoft else if (state.connected) SoftBlueBg else UrgentSoft
                val badgeFg = if (state.fbConnected) GreenOk else if (state.connected) NavyAccent else UrgentRed
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(badgeBg, RoundedCornerShape(8.dp))
                        .padding(horizontal = 10.dp, vertical = 8.dp)
                ) {
                    Text(
                        text = when {
                            !state.connected -> "Offline: ${state.connectionError}"
                            state.fbConnected -> "Firebase Firestore Connected — 1:1 Caregiver Auth"
                            else -> state.fbStatus
                        },
                        color = badgeFg,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                if (showServerBox) {
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = urlInput,
                        onValueChange = { urlInput = it },
                        label = { Text("Patient PC / Tunnel URL") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(onClick = {
                            urlInput = "http://10.0.2.2:5000"
                            onServerUrlSave(urlInput)
                        }) { Text("Emulator", fontSize = 11.sp) }
                        OutlinedButton(onClick = {
                            urlInput = "http://192.168.1.4:5000"
                            onServerUrlSave(urlInput)
                        }) { Text("Wi-Fi IP", fontSize = 11.sp) }
                        Button(onClick = { onServerUrlSave(urlInput) }) {
                            Text("Save", fontSize = 11.sp)
                        }
                    }
                }

                Spacer(Modifier.height(12.dp))
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    listOf("Sign In", "Register", "Forgot").forEachIndexed { idx, label ->
                        SegmentedButton(
                            selected = tab == idx,
                            onClick = {
                                tab = idx
                                onTabSwitch()
                            },
                            shape = SegmentedButtonDefaults.itemShape(idx, 3)
                        ) {
                            Text(label, fontSize = 12.sp, maxLines = 1)
                        }
                    }
                }

                Spacer(Modifier.height(12.dp))
                if (authError.isNotBlank()) {
                    Text(
                        authError,
                        color = UrgentRed,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(bottom = 8.dp)
                    )
                }
                if (authSuccess.isNotBlank()) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(GreenSoft, RoundedCornerShape(8.dp))
                            .padding(10.dp)
                    ) {
                        Text(authSuccess, color = GreenOk, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                    Spacer(Modifier.height(8.dp))
                }

                when (tab) {
                    0 -> {
                        Text("Caregiver Sign In", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold)
                        Text(
                            "Opens your synced 1:1 Patient dashboard from Firebase DB.",
                            fontSize = 12.sp,
                            color = MutedColor
                        )
                        Spacer(Modifier.height(10.dp))
                        OutlinedTextField(
                            value = loginEmail,
                            onValueChange = { loginEmail = it },
                            label = { Text("Caregiver Email *") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = loginPass,
                            onValueChange = { loginPass = it },
                            label = { Text("Password *") },
                            visualTransformation = PasswordVisualTransformation(),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(12.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            TextButton(onClick = {
                                fgEmail = loginEmail
                                tab = 2
                                onTabSwitch()
                            }) {
                                Text("Forgot Password?")
                            }
                            Button(
                                enabled = !busy,
                                onClick = { onLogin(loginEmail, loginPass) }
                            ) {
                                Text(if (busy) "Verifying..." else "Sign In")
                            }
                        }
                        Spacer(Modifier.height(12.dp))
                        Surface(
                            color = SoftBlueBg,
                            shape = RoundedCornerShape(10.dp),
                            border = androidx.compose.foundation.BorderStroke(1.dp, Color(0xFFBCC9D4)),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text("TEMPORARY EASY ACCESS", fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                                    Text("${state.tempEmail}  •  ${state.tempPassword}", fontSize = 12.sp, fontWeight = FontWeight.Bold, color = InkColor)
                                }
                                OutlinedButton(
                                    enabled = !busy,
                                    onClick = {
                                        loginEmail = state.tempEmail
                                        loginPass = state.tempPassword
                                        onLogin(state.tempEmail, state.tempPassword)
                                    }
                                ) {
                                    Text("Use Temp", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                                }
                            }
                        }
                    }
                    1 -> {
                        Text("New 1:1 Registration", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold)
                        Text("One caregiver is paired with one patient in Firebase DB.", fontSize = 12.sp, color = MutedColor)
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(
                                value = regPatName,
                                onValueChange = { regPatName = it },
                                label = { Text("Patient Name *") },
                                singleLine = true,
                                modifier = Modifier.weight(1.5f).bringIntoViewOnFocus()
                            )
                            OutlinedTextField(
                                value = regPatAge,
                                onValueChange = { regPatAge = it },
                                label = { Text("Age") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                singleLine = true,
                                modifier = Modifier.weight(0.7f).bringIntoViewOnFocus()
                            )
                        }
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = regCgName,
                            onValueChange = { regCgName = it },
                            label = { Text("Caregiver Name *") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = regEmail,
                            onValueChange = { regEmail = it },
                            label = { Text("Caregiver Email *") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = regPhone,
                            onValueChange = { regPhone = it },
                            label = { Text("Mobile (+91...) *") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(
                                value = regPin,
                                onValueChange = { regPin = it },
                                label = { Text("Password *") },
                                visualTransformation = PasswordVisualTransformation(),
                                singleLine = true,
                                modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                            )
                            OutlinedTextField(
                                value = regRep,
                                onValueChange = { regRep = it },
                                label = { Text("Confirm *") },
                                visualTransformation = PasswordVisualTransformation(),
                                singleLine = true,
                                modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                            )
                        }
                        Spacer(Modifier.height(10.dp))
                        Button(
                            enabled = !busy,
                            modifier = Modifier.fillMaxWidth(),
                            onClick = {
                                onRegister(
                                    regPatName,
                                    regPatAge.toIntOrNull() ?: 0,
                                    regCgName,
                                    regEmail,
                                    regPhone,
                                    regPin,
                                    regRep
                                )
                            }
                        ) {
                            Text(if (busy) "Registering..." else "Register in Firebase DB")
                        }
                    }
                    2 -> {
                        Text("Forgot Password", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold)
                        Text("Sends reset link & 6-digit code to Caregiver Gmail.", fontSize = 12.sp, color = MutedColor)
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = fgEmail,
                            onValueChange = { fgEmail = it },
                            label = { Text("Registered Caregiver Email *") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        if (!state.smtpConfigured) {
                            Spacer(Modifier.height(6.dp))
                            OutlinedTextField(
                                value = fgSmtpEmail,
                                onValueChange = { fgSmtpEmail = it },
                                label = { Text("Sender Gmail (if not configured)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                            )
                            Spacer(Modifier.height(6.dp))
                            OutlinedTextField(
                                value = fgSmtpPass,
                                onValueChange = { fgSmtpPass = it },
                                label = { Text("16-char Gmail App Password") },
                                visualTransformation = PasswordVisualTransformation(),
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                            )
                        }
                        Spacer(Modifier.height(8.dp))
                        Button(
                            enabled = !busy,
                            modifier = Modifier.fillMaxWidth(),
                            onClick = { onForgot(fgEmail, fgSmtpEmail, fgSmtpPass) }
                        ) {
                            Text("Send Reset Link & Code")
                        }
                        HorizontalDivider(modifier = Modifier.padding(vertical = 12.dp))
                        OutlinedTextField(
                            value = fgCode,
                            onValueChange = { fgCode = it },
                            label = { Text("6-Digit Code from Email") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(
                                value = fgNewPw,
                                onValueChange = { fgNewPw = it },
                                label = { Text("New Password") },
                                visualTransformation = PasswordVisualTransformation(),
                                singleLine = true,
                                modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                            )
                            OutlinedTextField(
                                value = fgRepPw,
                                onValueChange = { fgRepPw = it },
                                label = { Text("Confirm") },
                                visualTransformation = PasswordVisualTransformation(),
                                singleLine = true,
                                modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                            )
                        }
                        Spacer(Modifier.height(10.dp))
                        Button(
                            enabled = !busy,
                            colors = ButtonDefaults.buttonColors(containerColor = GreenOk),
                            modifier = Modifier.fillMaxWidth(),
                            onClick = {
                                onResetCode(fgEmail, fgCode, fgNewPw, fgRepPw) {
                                    loginEmail = fgEmail
                                    fgCode = ""
                                    fgNewPw = ""
                                    fgRepPw = ""
                                    tab = 0
                                }
                            }
                        ) {
                            Text("Verify Code & Update Password")
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun CaregiverDashboardContent(
    state: AacState,
    operations: List<PatientOperation>,
    phoneBle: PhoneBleState,
    serverUrl: String,
    voiceEnabled: Boolean,
    bgMonitorOn: Boolean,
    busy: Boolean,
    banner: UiBanner?,
    onDismissBanner: () -> Unit,
    onToggleVoice: () -> Unit,
    onToggleBgMonitor: (Boolean) -> Unit,
    onLock: () -> Unit,
    onAckAll: () -> Unit,
    onClearMessages: () -> Unit,
    onSpeakLast: () -> Unit,
    onSendReply: (String) -> Unit,
    onRefreshOps: () -> Unit,
    onAddFamily: (String, String, String) -> Unit,
    onUpdateFamily: (String, String, String, String, Boolean) -> Unit,
    onToggleFamily: (String, Boolean) -> Unit,
    onDeleteFamily: (String) -> Unit,
    onSetCallsEnabled: (Boolean) -> Unit,
    onHandleCall: (String) -> Unit,
    onClearCalls: () -> Unit,
    onToggleDevice: (String) -> Unit,
    onTurnAllDevicesOff: () -> Unit,
    onConnectPcSmartHome: (String) -> Unit,
    onDisconnectPcSmartHome: () -> Unit,
    onConnectPhoneSmartHome: (String) -> Unit,
    onDisconnectPhoneSmartHome: () -> Unit,
    onToggleMode: () -> Unit,
    onToggleEyeControl: (Boolean) -> Unit,
    onSetDwell: (Float) -> Unit,
    onSetTtsRate: (Int) -> Unit,
    onSetSmoothing: (Float) -> Unit,
    onSetConfirmFrames: (Int) -> Unit,
    onToggleClahe: () -> Unit,
    onCalibrate: () -> Unit,
    onVerifyAccuracy: () -> Unit,
    onRecentre: () -> Unit,
    onLockPatient: () -> Unit,
    onUnlockPatient: () -> Unit,
    onTestPcTts: () -> Unit,
    onTestSiren: () -> Unit,
    onAddMed: (String, String, String) -> Unit,
    onUpdateMed: (String, String, String, String, Boolean) -> Unit,
    onToggleMed: (String) -> Unit,
    onDeleteMed: (String) -> Unit,
    onSaveProfile: (String, Int, String) -> Unit,
    onSaveCaregiverProfile: (String, String) -> Unit,
    onSaveNotificationSettings: (String, String, Boolean, Boolean, String, String, String, String, String, String, String, String, String) -> Unit,
    onChangePassword: (String, String, String, () -> Unit) -> Unit,
    onTestMobileAlerts: () -> Unit,
    onServerUrlSave: (String) -> Unit
) {
    var selectedTab by remember { mutableIntStateOf(0) } // 0 Alerts, 1 Ops, 2 Family, 3 Controls, 4 Profile

    Scaffold(
        topBar = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(Color.White)
                    .statusBarsPadding()
                    .border(1.dp, LineColor)
                    .padding(horizontal = 14.dp, vertical = 10.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Image(
                            painter = painterResource(id = R.drawable.app_thumbnail),
                            contentDescription = "ET AAC Caregiver",
                            modifier = Modifier.size(36.dp).clip(RoundedCornerShape(9.dp))
                        )
                        Column {
                            Text("ET AAC CAREGIVER", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = MutedColor)
                            Text(
                                "1:1 Caregiver Console",
                                fontSize = 17.sp,
                                fontWeight = FontWeight.ExtraBold,
                                color = InkColor
                            )
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                        FilledTonalIconToggleButton(
                            checked = voiceEnabled,
                            onCheckedChange = { onToggleVoice() }
                        ) {
                            Icon(
                                if (voiceEnabled) Icons.AutoMirrored.Filled.VolumeUp else Icons.AutoMirrored.Filled.VolumeOff,
                                contentDescription = "Voice",
                                tint = if (voiceEnabled) GreenOk else MutedColor
                            )
                        }
                        IconButton(onClick = onLock) {
                            Icon(Icons.Default.Lock, contentDescription = "Lock", tint = UrgentRed)
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Surface(
                        color = GreenSoft,
                        shape = RoundedCornerShape(8.dp),
                        border = androidx.compose.foundation.BorderStroke(1.dp, Color(0xFFA5D6A7))
                    ) {
                        Text(
                            "Caregiver: ${state.caregiver.name}",
                            color = GreenOk,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.ExtraBold,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                        )
                    }
                    Surface(
                        color = SoftBlueBg,
                        shape = RoundedCornerShape(8.dp),
                        border = androidx.compose.foundation.BorderStroke(1.dp, Color(0xFFBCC9D4))
                    ) {
                        Text(
                            "Patient: ${state.patientName} (${state.patientId})",
                            color = NavyAccent,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.ExtraBold,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                        )
                    }
                }
            }
        },
        bottomBar = {
            NavigationBar(containerColor = Color.White) {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Default.Notifications, contentDescription = "Alerts") },
                    label = { Text("Alerts", fontSize = 11.sp, maxLines = 1) }
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1; onRefreshOps() },
                    icon = { Icon(Icons.Default.History, contentDescription = "Patient Ops") },
                    label = { Text("Ops", fontSize = 11.sp, maxLines = 1) }
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Default.Groups, contentDescription = "Family") },
                    label = { Text("Family", fontSize = 11.sp, maxLines = 1) }
                )
                NavigationBarItem(
                    selected = selectedTab == 3,
                    onClick = { selectedTab = 3 },
                    icon = { Icon(Icons.Default.Home, contentDescription = "Smart Home") },
                    label = { Text("Smart Home", fontSize = 10.sp, maxLines = 1) }
                )
                NavigationBarItem(
                    selected = selectedTab == 4,
                    onClick = { selectedTab = 4 },
                    icon = { Icon(Icons.Default.Person, contentDescription = "Profile") },
                    label = { Text("Profile", fontSize = 11.sp, maxLines = 1) }
                )
            }
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(PageBg)
                .padding(padding)
                .consumeWindowInsets(padding)
                .imePadding()
        ) {
            if (!state.connected) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(UrgentSoft)
                        .padding(10.dp)
                ) {
                    Text("Reconnecting to $serverUrl (${state.connectionError})", color = UrgentRed, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
            if (banner != null) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(if (banner.isError) UrgentSoft else GreenSoft)
                        .clickable { onDismissBanner() }
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        banner.text,
                        color = if (banner.isError) UrgentRed else GreenOk,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f)
                    )
                    Text("✕", color = MutedColor, fontWeight = FontWeight.Bold)
                }
            }
            if (state.unreadUrgent > 0 || state.medicationAlarmActive || (state.alert?.urgent == true)) {
                val isMedAlarm = state.medicationAlarmActive || (state.alert?.isMedication == true) ||
                    (state.alert?.text?.startsWith("Medicine time:", ignoreCase = true) == true)
                Surface(
                    color = UrgentRed,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                if (isMedAlarm) "⏰ MEDICATION REMINDER ALARM" else "🚨 EMERGENCY ALARM ACTIVE",
                                color = Color.White,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.ExtraBold
                            )
                            Text(
                                state.alert?.text?.ifBlank { "Medication time reached" } ?: "Medication time reached",
                                color = Color.White,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                        Spacer(Modifier.width(8.dp))
                        Button(
                            onClick = onAckAll,
                            colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = UrgentRed)
                        ) {
                            Text("STOP ALARM", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                        }
                    }
                }
            }
            when (selectedTab) {
                0 -> AlertsTab(state, serverUrl, bgMonitorOn, onToggleBgMonitor, onAckAll, onClearMessages, onSpeakLast, onSendReply, onHandleCall, onTestMobileAlerts)
                1 -> OperationsTab(state, operations, onRefreshOps)
                2 -> FamilyTab(state, onAddFamily, onUpdateFamily, onToggleFamily, onDeleteFamily, onSetCallsEnabled, onHandleCall, onClearCalls, onSaveNotificationSettings)
                3 -> ControlsTab(state, phoneBle, onToggleDevice, onTurnAllDevicesOff, onConnectPcSmartHome, onDisconnectPcSmartHome, onConnectPhoneSmartHome, onDisconnectPhoneSmartHome, onToggleMode, onToggleEyeControl, onSetDwell, onSetTtsRate, onSetSmoothing, onSetConfirmFrames, onToggleClahe, onCalibrate, onVerifyAccuracy, onRecentre, onLockPatient, onUnlockPatient, onTestPcTts, onTestSiren, onAddMed, onUpdateMed, onToggleMed, onDeleteMed)
                4 -> ProfileTab(state, serverUrl, bgMonitorOn, busy, onToggleBgMonitor, onSaveProfile, onSaveCaregiverProfile, onSaveNotificationSettings, onChangePassword, onTestMobileAlerts, onServerUrlSave, onLock)
            }
        }
    }
}

@Composable
private fun PatientLiveViewCard(serverUrl: String, unlocked: Boolean) {
    var liveOn by remember { mutableStateOf(true) }
    var frame by remember { mutableStateOf<ImageBitmap?>(null) }
    var statusText by remember { mutableStateOf("Connecting live feed...") }

    LaunchedEffect(serverUrl, unlocked, liveOn) {
        if (!unlocked || !liveOn) {
            if (!liveOn) statusText = "Paused"
            return@LaunchedEffect
        }
        withContext(Dispatchers.IO) {
            val base = serverUrl.trim().trimEnd('/').ifEmpty { "http://10.0.2.2:5000" }
            val decodeOpts = BitmapFactory.Options().apply {
                inSampleSize = 1
                inPreferredConfig = Bitmap.Config.RGB_565
            }
            val chunk = ByteArray(16384)
            var frameBuf = ByteArray(131072)
            var frameLen = 0
            var inFrame = false
            var lastUiMs = 0L

            while (isActive) {
                var conn: HttpURLConnection? = null
                try {
                    conn = (URL("$base/video_feed?w=360&q=58&fps=12").openConnection() as HttpURLConnection).apply {
                        connectTimeout = 4000
                        readTimeout = 6000
                        useCaches = false
                    }
                    val input = conn.inputStream
                    frameLen = 0
                    inFrame = false
                    while (isActive) {
                        val n = input.read(chunk)
                        if (n <= 0) break
                        var i = 0
                        while (i < n) {
                            val b = chunk[i].toInt() and 0xFF
                            if (!inFrame) {
                                if (b == 0xFF && i + 1 < n && (chunk[i + 1].toInt() and 0xFF) == 0xD8) {
                                    frameLen = 0
                                    frameBuf[frameLen++] = 0xFF.toByte()
                                    frameBuf[frameLen++] = 0xD8.toByte()
                                    inFrame = true
                                    i += 2
                                    continue
                                }
                                if (b == 0xFF && i + 1 == n) {
                                    // Handle split SOI across read boundary
                                    frameLen = 1
                                    frameBuf[0] = 0xFF.toByte()
                                } else if (frameLen == 1 && b == 0xD8) {
                                    frameBuf[1] = 0xD8.toByte()
                                    frameLen = 2
                                    inFrame = true
                                } else {
                                    frameLen = 0
                                }
                                i++
                            } else {
                                if (frameLen >= frameBuf.size) {
                                    if (frameBuf.size >= 512 * 1024) {
                                        inFrame = false
                                        frameLen = 0
                                        i++
                                        continue
                                    }
                                    frameBuf = frameBuf.copyOf(frameBuf.size * 2)
                                }
                                val prevByte = frameBuf[frameLen - 1].toInt() and 0xFF
                                frameBuf[frameLen++] = b.toByte()
                                if (prevByte == 0xFF && b == 0xD9) {
                                    inFrame = false
                                    val nowMs = System.currentTimeMillis()
                                    if (nowMs - lastUiMs >= 65L) {
                                        lastUiMs = nowMs
                                        val bmp = BitmapFactory.decodeByteArray(frameBuf, 0, frameLen, decodeOpts)
                                        if (bmp != null) {
                                            val img = bmp.asImageBitmap()
                                            withContext(Dispatchers.Main) {
                                                frame = img
                                                statusText = "LIVE"
                                            }
                                        }
                                    }
                                    frameLen = 0
                                }
                                i++
                            }
                        }
                    }
                } catch (_: Exception) {
                    withContext(Dispatchers.Main) { statusText = "Reconnecting live view..." }
                    delay(600L)
                } finally {
                    runCatching { conn?.disconnect() }
                }
            }
        }
    }

    Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("PATIENT LIVE VIEW", fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                    Text(
                        statusText,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        color = if (statusText == "LIVE") GreenOk else MutedColor
                    )
                }
                OutlinedButton(onClick = { liveOn = !liveOn }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                    Text(if (liveOn) "Pause" else "Resume", fontSize = 11.sp)
                }
            }
            Spacer(Modifier.height(8.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(175.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0xFF0F172A)),
                contentAlignment = Alignment.Center
            ) {
                val bmp = frame
                if (bmp != null && liveOn) {
                    Image(
                        bitmap = bmp,
                        contentDescription = "Patient live camera feed",
                        contentScale = ContentScale.Fit,
                        modifier = Modifier.fillMaxSize()
                    )
                } else {
                    Text(statusText, color = Color(0xFFCBD5E1), fontSize = 12.sp)
                }
            }
        }
    }
}

@Composable
private fun AlertsTab(
    state: AacState,
    serverUrl: String,
    bgMonitorOn: Boolean,
    onToggleBgMonitor: (Boolean) -> Unit,
    onAckAll: () -> Unit,
    onClearMessages: () -> Unit,
    onSpeakLast: () -> Unit,
    onSendReply: (String) -> Unit,
    onHandleCall: (String) -> Unit,
    onTestMobileAlerts: () -> Unit
) {
    var replyText by remember { mutableStateOf("") }
    val newest = state.messages.firstOrNull()

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 12.dp, top = 12.dp, end = 12.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        if (state.callStatus != null && !state.callStatus.handled) {
            item {
                val cs = state.callStatus
                Card(
                    colors = CardDefaults.cardColors(containerColor = if (cs.ok) GreenSoft else WarnSoft),
                    shape = RoundedCornerShape(10.dp),
                    border = androidx.compose.foundation.BorderStroke(1.dp, if (cs.ok) Color(0xFFA5D6A7) else WarnOrange)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                "PATIENT CALL: ${cs.state.uppercase(Locale.US)}",
                                fontSize = 10.sp,
                                fontWeight = FontWeight.ExtraBold,
                                color = if (cs.ok) GreenOk else UrgentRed
                            )
                            Text(cs.message.ifBlank { "Calling ${cs.targetName} (${cs.targetPhone})" }, fontSize = 13.sp, fontWeight = FontWeight.Bold, color = InkColor)
                        }
                        TextButton(onClick = { onHandleCall(cs.id) }) {
                            Text("Handled", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }
        }

        if (state.alert != null) {
            item {
                val urgent = state.alert.urgent
                Card(
                    colors = CardDefaults.cardColors(containerColor = if (urgent) UrgentRed else WarnOrange),
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            val alertLabel = when {
                                state.alert.isMedication || state.medicationAlarmActive -> "⏰ MEDICATION ALARM"
                                urgent -> "EMERGENCY SOS"
                                else -> "NEW ALERT"
                            }
                            Text(alertLabel, color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                            Text("${state.alert.time} — ${state.alert.text}", color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                        }
                        Spacer(Modifier.width(8.dp))
                        Button(
                            onClick = onAckAll,
                            colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = UrgentRed)
                        ) {
                            Text("Ack", fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }
        }

        item {
            Card(
                colors = CardDefaults.cardColors(
                    containerColor = if (newest?.urgent == true) UrgentSoft else if (newest?.call == true) WarnSoft else Color.White
                ),
                shape = RoundedCornerShape(12.dp)
            ) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text("LATEST SPOKEN REQUEST", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = MutedColor)
                    Spacer(Modifier.height(4.dp))
                    Text(
                        newest?.text ?: "No requests yet",
                        fontSize = 22.sp,
                        fontWeight = FontWeight.ExtraBold,
                        color = if (newest?.urgent == true) UrgentRed else InkColor
                    )
                    if (newest != null) {
                        Text(
                            formatEpoch(newest.ts.toLong()),
                            fontSize = 12.sp,
                            color = MutedColor
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = onAckAll, modifier = Modifier.weight(1f)) {
                            Text("Mark Read", fontSize = 12.sp)
                        }
                        OutlinedButton(onClick = onSpeakLast, modifier = Modifier.weight(1f)) {
                            Text("Hear Again", fontSize = 12.sp)
                        }
                    }
                }
            }
        }

        item {
            PatientLiveViewCard(serverUrl = serverUrl, unlocked = state.cgUnlocked)
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text("REPLY TO PATIENT SCREEN (TTS • AUTO-CLOSES 5s)", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = NavyAccent)
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(
                            value = replyText,
                            onValueChange = { replyText = it },
                            placeholder = { Text("Speak reply on patient PC...") },
                            singleLine = true,
                            modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                        )
                        Button(onClick = {
                            onSendReply(replyText)
                            replyText = ""
                        }) { Text("Send") }
                    }
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("I am coming now.", "Help is on the way.", "Wait 2 mins.").forEach { q ->
                            AssistChip(
                                onClick = { onSendReply(q) },
                                label = { Text(q, fontSize = 11.sp, maxLines = 1) }
                            )
                        }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("MOBILE NOTIFICATIONS", fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                        Text(
                            if (bgMonitorOn) "Background phone alerts ON (${if (state.ntfyEnabled) "ntfy + Email" else "Local Push"})"
                            else "Background monitor paused (foreground only)",
                            fontSize = 12.sp,
                            color = InkColor
                        )
                    }
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        TextButton(onClick = onTestMobileAlerts) { Text("Test Push", fontSize = 11.sp) }
                        Switch(checked = bgMonitorOn, onCheckedChange = onToggleBgMonitor)
                    }
                }
            }
        }

        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("INBOX (${state.messages.size})", fontSize = 12.sp, fontWeight = FontWeight.ExtraBold, color = MutedColor)
                TextButton(onClick = onClearMessages) { Text("Clear List", fontSize = 12.sp) }
            }
        }

        items(state.messages.take(100), key = { "${it.id}_${it.ts}" }) { m ->
            val bg = when {
                m.urgent -> UrgentSoft
                !m.read -> WarnSoft
                else -> Color.White
            }
            Card(colors = CardDefaults.cardColors(containerColor = bg), shape = RoundedCornerShape(10.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            (if (m.call) "📞 " else "") + m.text,
                            fontWeight = if (!m.read || m.urgent) FontWeight.Bold else FontWeight.Medium,
                            fontSize = 14.sp,
                            color = if (m.urgent) UrgentRed else InkColor
                        )
                        Text(formatEpoch(m.ts.toLong()), fontSize = 11.sp, color = MutedColor)
                    }
                    if (m.urgent) {
                        Text("SOS", color = Color.White, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                            modifier = Modifier.background(UrgentRed, RoundedCornerShape(4.dp)).padding(horizontal = 6.dp, vertical = 2.dp))
                    } else if (!m.read) {
                        Text("NEW", color = Color.White, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                            modifier = Modifier.background(WarnOrange, RoundedCornerShape(4.dp)).padding(horizontal = 6.dp, vertical = 2.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun OperationsTab(
    state: AacState,
    operations: List<PatientOperation>,
    onRefreshOps: () -> Unit
) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("FIREBASE PATIENT OPERATIONS LOG", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                        Text(
                            "patients/${state.patientId}/patient_operations (${operations.size})",
                            fontSize = 12.sp,
                            color = MutedColor
                        )
                    }
                    IconButton(onClick = onRefreshOps) {
                        Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = NavyAccent)
                    }
                }
            }
        }

        if (operations.isEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                    Text(
                        "No patient operations recorded yet for ${state.patientName}. Selections, navigation, device toggles & SOS actions will appear here automatically.",
                        fontSize = 13.sp,
                        color = MutedColor,
                        modifier = Modifier.padding(16.dp)
                    )
                }
            }
        } else {
            items(operations, key = { it.opId.ifBlank { "${it.timestamp}_${it.detail}" } }) { op ->
                Card(
                    colors = CardDefaults.cardColors(containerColor = if (op.urgent) UrgentSoft else Color.White),
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(
                                op.operationType.uppercase(Locale.US),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.ExtraBold,
                                color = if (op.urgent) UrgentRed else NavyAccent
                            )
                            Text(formatEpoch(op.timestamp), fontSize = 11.sp, color = MutedColor)
                        }
                        Spacer(Modifier.height(4.dp))
                        Text(op.detail, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = InkColor)
                        val opMeta = listOfNotNull(
                            op.category.takeIf { it.isNotBlank() },
                            op.appliance.takeIf { it.isNotBlank() }?.let { "$it=${op.command}" }
                        ).joinToString(" • ")
                        if (opMeta.isNotBlank()) {
                            Text(opMeta, fontSize = 11.sp, color = MutedColor)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun FamilyTab(
    state: AacState,
    onAddFamily: (String, String, String) -> Unit,
    onUpdateFamily: (String, String, String, String, Boolean) -> Unit,
    onToggleFamily: (String, Boolean) -> Unit,
    onDeleteFamily: (String) -> Unit,
    onSetCallsEnabled: (Boolean) -> Unit,
    onHandleCall: (String) -> Unit,
    onClearCalls: () -> Unit,
    onSaveNotificationSettings: (String, String, Boolean, Boolean, String, String, String, String, String, String, String, String, String) -> Unit
) {
    var famName by remember { mutableStateOf("") }
    var famRelation by remember { mutableStateOf("") }
    var famPhone by remember { mutableStateOf("") }
    var editingMember by remember { mutableStateOf<FamilyMember?>(null) }
    var showTwilioBox by remember { mutableStateOf(false) }
    var twSid by remember { mutableStateOf("") }
    var twTok by remember { mutableStateOf("") }
    var twFrom by remember(state.twilioFrom) { mutableStateOf(state.twilioFrom) }

    editingMember?.let { em ->
        var edName by remember(em.id) { mutableStateOf(em.name) }
        var edRel by remember(em.id) { mutableStateOf(em.relation) }
        var edPhone by remember(em.id) { mutableStateOf(em.phone) }
        var edActive by remember(em.id) { mutableStateOf(em.active) }
        AlertDialog(
            onDismissRequest = { editingMember = null },
            title = { Text("Edit Family Contact", fontWeight = FontWeight.Bold) },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedTextField(value = edName, onValueChange = { edName = it }, label = { Text("Name *") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    OutlinedTextField(value = edRel, onValueChange = { edRel = it }, label = { Text("Relation") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    OutlinedTextField(
                        value = edPhone, onValueChange = { edPhone = it },
                        label = { Text("Mobile Number *") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text("Visible on Patient Call Screen", fontSize = 13.sp)
                        Switch(checked = edActive, onCheckedChange = { edActive = it })
                    }
                }
            },
            confirmButton = {
                Button(onClick = {
                    onUpdateFamily(em.id, edName, edPhone, edRel, edActive)
                    editingMember = null
                }) { Text("Save") }
            },
            dismissButton = {
                TextButton(onClick = { editingMember = null }) { Text("Cancel") }
            }
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 12.dp, top = 12.dp, end = 12.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("CALL MANAGEMENT (PATIENT SIDE ONLY)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                            Text(
                                if (state.callsEnabled) "Outbound patient calling enabled" else "Outbound calling paused by caregiver",
                                fontSize = 12.sp,
                                color = if (state.callsEnabled) GreenOk else UrgentRed,
                                fontWeight = FontWeight.Bold
                            )
                        }
                        Switch(checked = state.callsEnabled, onCheckedChange = onSetCallsEnabled)
                    }
                    Spacer(Modifier.height(6.dp))
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            if (state.twilioConfigured) "Twilio Ready (${state.twilioFrom} • ${state.twilioSidHint})" else "Twilio credentials not set",
                            fontSize = 11.sp,
                            color = MutedColor
                        )
                        TextButton(onClick = { showTwilioBox = !showTwilioBox }) {
                            Text(if (showTwilioBox) "Hide Twilio" else "Twilio Setup", fontSize = 11.sp)
                        }
                    }
                    if (showTwilioBox) {
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = twSid, onValueChange = { twSid = it },
                            label = { Text("Twilio Account SID (leave blank to keep)") },
                            singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = twTok, onValueChange = { twTok = it },
                            label = { Text("Twilio Auth Token (leave blank to keep)") },
                            visualTransformation = PasswordVisualTransformation(),
                            singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(6.dp))
                        OutlinedTextField(
                            value = twFrom, onValueChange = { twFrom = it },
                            label = { Text("Twilio From Number (+1...)") },
                            singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                        )
                        Spacer(Modifier.height(8.dp))
                        Button(
                            onClick = {
                                onSaveNotificationSettings(
                                    state.caregiverPhone, state.ntfyTopic, state.ntfyEnabled, state.callsEnabled,
                                    "", "", twSid, twTok, twFrom, "", "", "", ""
                                )
                                twSid = ""
                                twTok = ""
                                showTwilioBox = false
                            },
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("Save Call Gateway Settings") }
                    }
                }
            }
        }

        if (state.callHistory.isNotEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                    Column(modifier = Modifier.padding(14.dp)) {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                            Text("PATIENT CALL LOG (${state.callHistory.size})", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                            Row {
                                TextButton(onClick = { onHandleCall("") }) { Text("Handle All", fontSize = 11.sp) }
                                TextButton(onClick = onClearCalls) { Text("Clear", fontSize = 11.sp, color = UrgentRed) }
                            }
                        }
                        state.callHistory.take(8).forEach { cr ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 4.dp)
                                    .border(1.dp, LineColor, RoundedCornerShape(8.dp))
                                    .padding(8.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text("${cr.targetName} (${cr.targetPhone})", fontSize = 13.sp, fontWeight = FontWeight.Bold)
                                    Text("${cr.time} • ${cr.state.uppercase(Locale.US)} — ${cr.message}", fontSize = 11.sp, color = if (cr.ok) MutedColor else UrgentRed, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                }
                                if (!cr.handled) {
                                    TextButton(onClick = { onHandleCall(cr.id) }) { Text("Done", fontSize = 11.sp) }
                                } else {
                                    Text("DONE", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = GreenOk, modifier = Modifier.padding(horizontal = 6.dp))
                                }
                            }
                        }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text("CAREGIVER & FAMILY CALLING (PATIENT SIDE)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                    Spacer(Modifier.height(4.dp))
                    Text(
                        "Patient Call menu shows Caregiver + active Family Members only. Selecting any contact dials their phone directly via Twilio.",
                        fontSize = 12.sp,
                        color = MutedColor
                    )
                    Spacer(Modifier.height(8.dp))
                    val primaryPhone = state.caregiverPhone.ifBlank { state.familyPhone }
                    Surface(
                        color = GreenSoft,
                        shape = RoundedCornerShape(8.dp),
                        border = androidx.compose.foundation.BorderStroke(1.dp, Color(0xFFA5D6A7)),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
                            Text("PRIMARY CAREGIVER CONTACT", fontSize = 9.sp, fontWeight = FontWeight.ExtraBold, color = GreenOk)
                            Text(
                                "${state.caregiver.name} • ${primaryPhone.ifBlank { "Set phone in Profile tab" }}",
                                fontSize = 13.sp,
                                fontWeight = FontWeight.Bold,
                                color = InkColor
                            )
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    Text("ADD FAMILY MEMBER", fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, color = MutedColor)
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = famName,
                            onValueChange = { famName = it },
                            label = { Text("Name *") },
                            placeholder = { Text("Mom") },
                            singleLine = true,
                            modifier = Modifier.weight(1.2f).bringIntoViewOnFocus()
                        )
                        OutlinedTextField(
                            value = famRelation,
                            onValueChange = { famRelation = it },
                            label = { Text("Relation") },
                            placeholder = { Text("Mother") },
                            singleLine = true,
                            modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                        )
                    }
                    Spacer(Modifier.height(6.dp))
                    OutlinedTextField(
                        value = famPhone,
                        onValueChange = { famPhone = it },
                        label = { Text("Mobile Number (+91...) *") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Spacer(Modifier.height(10.dp))
                    Button(
                        onClick = {
                            onAddFamily(famName, famPhone, famRelation)
                            if (famName.isNotBlank() && famPhone.isNotBlank()) {
                                famName = ""
                                famRelation = ""
                                famPhone = ""
                            }
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.Default.PersonAdd, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Add Family Member", fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        item {
            Text(
                "SAVED CONTACTS (${state.familyMembers.size})",
                fontSize = 12.sp,
                fontWeight = FontWeight.ExtraBold,
                color = MutedColor
            )
        }

        if (state.familyMembers.isEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(10.dp)) {
                    Text(
                        "No family members added yet for ${state.patientName}. Add Mom, Dad, or relatives above.",
                        fontSize = 13.sp,
                        color = MutedColor,
                        modifier = Modifier.padding(14.dp)
                    )
                }
            }
        } else {
            items(state.familyMembers, key = { it.id.ifBlank { "${it.name}_${it.phone}" } }) { fm ->
                Card(
                    colors = CardDefaults.cardColors(containerColor = if (fm.active) Color.White else Color(0xFFF1F5F9)),
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(fm.name, fontSize = 15.sp, fontWeight = FontWeight.ExtraBold, color = InkColor)
                                Surface(color = SoftBlueBg, shape = RoundedCornerShape(4.dp)) {
                                    Text(
                                        fm.relation,
                                        color = NavyAccent,
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Bold,
                                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                    )
                                }
                                if (!fm.active) {
                                    Surface(color = WarnSoft, shape = RoundedCornerShape(4.dp)) {
                                        Text("PAUSED", color = WarnOrange, fontSize = 9.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 5.dp, vertical = 2.dp))
                                    }
                                }
                            }
                            Text(fm.phone, fontSize = 12.sp, color = MutedColor)
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            TextButton(onClick = { onToggleFamily(fm.id, !fm.active) }) {
                                Text(if (fm.active) "Pause" else "Enable", fontSize = 11.sp)
                            }
                            IconButton(onClick = { editingMember = fm }) {
                                Icon(Icons.Default.Edit, contentDescription = "Edit", tint = NavyAccent, modifier = Modifier.size(18.dp))
                            }
                            IconButton(onClick = { onDeleteFamily(fm.id) }) {
                                Icon(Icons.Default.Delete, contentDescription = "Remove", tint = UrgentRed, modifier = Modifier.size(18.dp))
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ControlsTab(
    state: AacState,
    phoneBle: PhoneBleState,
    onToggleDevice: (String) -> Unit,
    onTurnAllDevicesOff: () -> Unit,
    onConnectPcSmartHome: (String) -> Unit,
    onDisconnectPcSmartHome: () -> Unit,
    onConnectPhoneSmartHome: (String) -> Unit,
    onDisconnectPhoneSmartHome: () -> Unit,
    onToggleMode: () -> Unit,
    onToggleEyeControl: (Boolean) -> Unit,
    onSetDwell: (Float) -> Unit,
    onSetTtsRate: (Int) -> Unit,
    onSetSmoothing: (Float) -> Unit,
    onSetConfirmFrames: (Int) -> Unit,
    onToggleClahe: () -> Unit,
    onCalibrate: () -> Unit,
    onVerifyAccuracy: () -> Unit,
    onRecentre: () -> Unit,
    onLockPatient: () -> Unit,
    onUnlockPatient: () -> Unit,
    onTestPcTts: () -> Unit,
    onTestSiren: () -> Unit,
    onAddMed: (String, String, String) -> Unit,
    onUpdateMed: (String, String, String, String, Boolean) -> Unit,
    onToggleMed: (String) -> Unit,
    onDeleteMed: (String) -> Unit
) {
    var dwellSlider by remember(state.dwellSec) { mutableFloatStateOf(state.dwellSec) }
    var rateSlider by remember(state.ttsRate) { mutableFloatStateOf(state.ttsRate.toFloat()) }
    var smoothSlider by remember(state.smoothAlpha) { mutableFloatStateOf(state.smoothAlpha) }
    var confirmSlider by remember(state.confirmFrames) { mutableFloatStateOf(state.confirmFrames.toFloat()) }
    var medName by remember { mutableStateOf("") }
    var medDose by remember { mutableStateOf("") }
    var medHour by remember { mutableStateOf("09") }
    var medMin by remember { mutableStateOf("00") }
    var medAmPm by remember { mutableStateOf("AM") }
    var medFormErr by remember { mutableStateOf("") }
    var editingMed by remember { mutableStateOf<MedicationItem?>(null) }
    var bleNameInput by remember(state.bleName) { mutableStateOf(state.bleName.ifBlank { "AAC-Room" }) }
    val context = LocalContext.current
    val blePermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grants ->
        if (grants.values.all { it }) {
            onConnectPhoneSmartHome(bleNameInput)
        }
    }

    fun requestOrConnectPhoneBle() {
        val needed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        val allGranted = needed.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
        if (allGranted) {
            onConnectPhoneSmartHome(bleNameInput)
        } else {
            blePermLauncher.launch(needed)
        }
    }

    editingMed?.let { em ->
        val initT = remember(em.id) { parseTimeTo12h(em.times.firstOrNull() ?: "09:00 AM") }
        var edName by remember(em.id) { mutableStateOf(em.medicine) }
        var edDose by remember(em.id) { mutableStateOf(em.dosage) }
        var edHour by remember(em.id) { mutableStateOf(initT.first) }
        var edMin by remember(em.id) { mutableStateOf(initT.second) }
        var edAmPm by remember(em.id) { mutableStateOf(initT.third) }
        var edActive by remember(em.id) { mutableStateOf(em.active) }
        var edErr by remember(em.id) { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { editingMed = null },
            title = { Text("Edit Medication Reminder", fontWeight = FontWeight.Bold) },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (edErr.isNotBlank()) {
                        Text(edErr, color = UrgentRed, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                    OutlinedTextField(
                        value = edName, onValueChange = { edName = it },
                        label = { Text("Medicine Name *") }, singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    OutlinedTextField(
                        value = edDose, onValueChange = { edDose = it },
                        label = { Text("Dosage") }, singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    MedTimeAmPmRow(
                        hour = edHour, onHour = { edHour = it.filter(Char::isDigit).take(2) },
                        minute = edMin, onMinute = { edMin = it.filter(Char::isDigit).take(2) },
                        amPm = edAmPm, onAmPm = { edAmPm = it }
                    )
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text("Alarm Active", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        Switch(checked = edActive, onCheckedChange = { edActive = it })
                    }
                }
            },
            confirmButton = {
                Button(onClick = {
                    val fmt = format12hTimeOrNull(edHour, edMin, edAmPm)
                    if (edName.isBlank() || fmt == null) {
                        edErr = "Enter valid medicine name, hour (1-12), and min (0-59)."
                    } else {
                        onUpdateMed(em.id, edName, edDose, fmt, edActive)
                        editingMed = null
                    }
                }) { Text("Save") }
            },
            dismissButton = {
                TextButton(onClick = { editingMed = null }) { Text("Cancel") }
            }
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 12.dp, top = 12.dp, end = 12.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("SMART HOME & ROOM (ESP32 BLE)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                            Text(
                                "Connect to Smart Home and control room appliances just like Patient.",
                                fontSize = 11.sp,
                                color = MutedColor
                            )
                        }
                        Surface(
                            color = if (state.bleConnected || phoneBle.connected) GreenSoft else WarnSoft,
                            shape = RoundedCornerShape(8.dp)
                        ) {
                            Text(
                                when {
                                    phoneBle.connected -> "PHONE BLE ON"
                                    state.bleConnected -> "PC BLE ON"
                                    else -> "SCANNING / OFF"
                                },
                                color = if (state.bleConnected || phoneBle.connected) GreenOk else WarnOrange,
                                fontSize = 10.sp,
                                fontWeight = FontWeight.ExtraBold,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                            )
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    Surface(
                        color = SoftBlueBg,
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            Text("Patient PC Smart Home: ${state.bleStatus}", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = InkColor)
                            Text("Phone Bluetooth: ${phoneBle.statusText}", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = if (phoneBle.connected) GreenOk else MutedColor)
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = bleNameInput,
                        onValueChange = { bleNameInput = it },
                        label = { Text("ESP32 Smart Home Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Button(
                            onClick = { onConnectPcSmartHome(bleNameInput) },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text(if (state.bleConnected) "Reconnect PC" else "Connect PC", fontSize = 11.sp, maxLines = 1)
                        }
                        OutlinedButton(
                            onClick = {
                                if (phoneBle.connected || phoneBle.scanning) onDisconnectPhoneSmartHome()
                                else requestOrConnectPhoneBle()
                            },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text(
                                when {
                                    phoneBle.connected -> "Disconnect BT"
                                    phoneBle.scanning -> "Stop Scan"
                                    else -> "Connect Phone BT"
                                },
                                fontSize = 11.sp,
                                maxLines = 1
                            )
                        }
                        if (state.bleConnected) {
                            TextButton(onClick = onDisconnectPcSmartHome) {
                                Text("Off PC", fontSize = 11.sp, color = UrgentRed)
                            }
                        }
                    }

                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(
                            Triple("light1", "💡 Light 1", state.devices.light1),
                            Triple("light2", "💡 Light 2", state.devices.light2),
                            Triple("fan", "💨 Fan", state.devices.fan)
                        ).forEach { (id, label, isOn) ->
                            Button(
                                onClick = { onToggleDevice(id) },
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = if (isOn) GreenOk else Color(0xFFE2E8F0),
                                    contentColor = if (isOn) Color.White else InkColor
                                ),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("$label\n${if (isOn) "ON" else "OFF"}", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text("EYE TRACKING, CALIBRATION & VOICE CONTROLS", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(onClick = onCalibrate, modifier = Modifier.weight(1f)) { Text("Calibrate", fontSize = 11.sp) }
                        OutlinedButton(onClick = onVerifyAccuracy, modifier = Modifier.weight(1f)) { Text("Accuracy", fontSize = 11.sp) }
                        OutlinedButton(onClick = onRecentre, modifier = Modifier.weight(1f)) { Text("Re-centre", fontSize = 11.sp) }
                    }
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(onClick = onToggleMode, modifier = Modifier.weight(1f)) {
                            Text("Mode: ${state.mode.replaceFirstChar { it.uppercase() }}", fontSize = 11.sp)
                        }
                        OutlinedButton(onClick = onTestPcTts, modifier = Modifier.weight(1f)) {
                            Text("Test TTS", fontSize = 11.sp)
                        }
                        OutlinedButton(onClick = onTestSiren, modifier = Modifier.weight(1f)) {
                            Text("Test Siren", fontSize = 11.sp)
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    Text("Dwell Hold: ${String.format(Locale.US, "%.1f", dwellSlider)} s", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    Slider(
                        value = dwellSlider,
                        onValueChange = { dwellSlider = it },
                        onValueChangeFinished = { onSetDwell(dwellSlider) },
                        valueRange = 1.0f..3.5f
                    )
                    Text("TTS Speed: ${rateSlider.toInt()}", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    Slider(
                        value = rateSlider,
                        onValueChange = { rateSlider = it },
                        onValueChangeFinished = { onSetTtsRate(rateSlider.toInt()) },
                        valueRange = -4f..4f,
                        steps = 7
                    )
                    Text("Smoothing Alpha: ${String.format(Locale.US, "%.2f", smoothSlider)}", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    Slider(
                        value = smoothSlider,
                        onValueChange = { smoothSlider = it },
                        onValueChangeFinished = { onSetSmoothing(smoothSlider) },
                        valueRange = 0.05f..0.60f
                    )
                    Text("Confirm Frames: ${confirmSlider.toInt()}", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    Slider(
                        value = confirmSlider,
                        onValueChange = { confirmSlider = it },
                        onValueChangeFinished = { onSetConfirmFrames(confirmSlider.toInt()) },
                        valueRange = 1f..15f,
                        steps = 13
                    )
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text("Eye Control Active on Patient PC", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        Switch(checked = state.eyeControl, onCheckedChange = onToggleEyeControl)
                    }
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text("CLAHE Low-Light Enhancement", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        Switch(checked = state.clahe, onCheckedChange = { onToggleClahe() })
                    }
                    Spacer(Modifier.height(6.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            "Patient Screen: ${if (state.patientUnlocked) "UNLOCKED" else "LOCKED"}",
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                            color = if (state.patientUnlocked) GreenOk else UrgentRed
                        )
                    }
                    Spacer(Modifier.height(4.dp))
                    if (state.patientUnlocked) {
                        OutlinedButton(
                            onClick = onLockPatient,
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = UrgentRed),
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("Lock Patient Screen Remotely") }
                    } else {
                        Button(
                            onClick = onUnlockPatient,
                            colors = ButtonDefaults.buttonColors(containerColor = GreenOk),
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("Unlock Patient Screen Remotely") }
                    }
                }
            }
        }

        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text("MEDICATION REMINDERS (FIREBASE)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                    Text(
                        "Triggers a loud looping alarm on Patient PC & Caregiver Phone at the assigned time (AM/PM) until acknowledged.",
                        fontSize = 11.sp,
                        color = MutedColor
                    )
                    if (medFormErr.isNotBlank()) {
                        Spacer(Modifier.height(4.dp))
                        Text(medFormErr, fontSize = 11.sp, fontWeight = FontWeight.Bold, color = UrgentRed)
                    }
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = medName,
                        onValueChange = { medName = it; medFormErr = "" },
                        label = { Text("Medicine Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Spacer(Modifier.height(6.dp))
                    OutlinedTextField(
                        value = medDose,
                        onValueChange = { medDose = it },
                        label = { Text("Dosage (e.g. 500 mg)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                    )
                    Spacer(Modifier.height(6.dp))
                    MedTimeAmPmRow(
                        hour = medHour,
                        onHour = { medHour = it.filter(Char::isDigit).take(2); medFormErr = "" },
                        minute = medMin,
                        onMinute = { medMin = it.filter(Char::isDigit).take(2); medFormErr = "" },
                        amPm = medAmPm,
                        onAmPm = { medAmPm = it }
                    )
                    Spacer(Modifier.height(8.dp))
                    val medFocusManager = LocalFocusManager.current
                    Button(
                        onClick = {
                            val fmt = format12hTimeOrNull(medHour, medMin, medAmPm)
                            if (medName.isBlank() || fmt == null) {
                                medFormErr = "Enter Medicine Name, Hour (1-12), and Min (0-59)."
                            } else {
                                onAddMed(medName, medDose, fmt)
                                medName = ""
                                medDose = ""
                                medFormErr = ""
                                medFocusManager.clearFocus()
                            }
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Add Reminder") }
                }
            }
        }

        if (state.medications.isNotEmpty()) {
            items(state.medications, key = { "med_${it.id}" }) { m ->
                val dispTimes = m.times.joinToString(", ") { parseTimeTo12h(it).let { p -> "${p.first}:${p.second} ${p.third}" } }
                Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(10.dp)) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp)
                    ) {
                        Text("${m.medicine} ($dispTimes)", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        Text("${m.dosage.ifBlank { "No dosage noted" }} • ${if (m.active) "Active" else "Paused"}", fontSize = 11.sp, color = MutedColor)
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                            TextButton(onClick = { editingMed = m }) {
                                Text("Edit", fontSize = 11.sp)
                            }
                            TextButton(onClick = { onToggleMed(m.id) }) {
                                Text(if (m.active) "Pause" else "Resume", fontSize = 11.sp)
                            }
                            TextButton(onClick = { onDeleteMed(m.id) }) {
                                Text("Delete", color = UrgentRed, fontSize = 11.sp)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ProfileTab(
    state: AacState,
    serverUrl: String,
    bgMonitorOn: Boolean,
    busy: Boolean,
    onToggleBgMonitor: (Boolean) -> Unit,
    onSaveProfile: (String, Int, String) -> Unit,
    onSaveCaregiverProfile: (String, String) -> Unit,
    onSaveNotificationSettings: (String, String, Boolean, Boolean, String, String, String, String, String, String, String, String, String) -> Unit,
    onChangePassword: (String, String, String, () -> Unit) -> Unit,
    onTestMobileAlerts: () -> Unit,
    onServerUrlSave: (String) -> Unit,
    onLock: () -> Unit
) {
    val context = LocalContext.current
    var cgName by remember(state.caregiver.name) { mutableStateOf(state.caregiver.name) }
    var cgPhone by remember(state.caregiverPhone) { mutableStateOf(state.caregiverPhone) }
    var patName by remember(state.patientName) { mutableStateOf(state.patientName) }
    var patAge by remember(state.patientAge) { mutableStateOf(state.patientAge.toString()) }
    var patLang by remember(state.patientLanguage) { mutableStateOf(state.patientLanguage) }
    var ntfyTopic by remember(state.ntfyTopic) { mutableStateOf(state.ntfyTopic) }
    var ntfyOn by remember(state.ntfyEnabled) { mutableStateOf(state.ntfyEnabled) }
    var showBridges by remember { mutableStateOf(false) }
    var smtpEmail by remember(state.smtpEmail) { mutableStateOf(state.smtpEmail) }
    var smtpPass by remember { mutableStateOf("") }
    var tgTok by remember { mutableStateOf("") }
    var tgChat by remember { mutableStateOf("") }
    var waKey by remember { mutableStateOf("") }
    var hookUrl by remember { mutableStateOf("") }

    var currPw by remember { mutableStateOf("") }
    var newPw by remember { mutableStateOf("") }
    var repPw by remember { mutableStateOf("") }
    var urlInput by remember(serverUrl) { mutableStateOf(serverUrl) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(start = 12.dp, top = 12.dp, end = 12.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("1:1 CAREGIVER ACCOUNT (FIREBASE)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Text("Signed in: ${state.caregiver.email}", fontSize = 12.sp, color = MutedColor)
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = cgName,
                    onValueChange = { cgName = it },
                    label = { Text("Caregiver Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(6.dp))
                OutlinedTextField(
                    value = cgPhone,
                    onValueChange = { cgPhone = it },
                    label = { Text("Caregiver Alert Mobile (+91...)") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(8.dp))
                Button(onClick = { onSaveCaregiverProfile(cgName, cgPhone) }, modifier = Modifier.fillMaxWidth()) {
                    Text("Save Caregiver Profile")
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("MOBILE NOTIFICATIONS & PUSH CHANNELS", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Spacer(Modifier.height(6.dp))
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Background Phone Alert Service", fontSize = 13.sp, fontWeight = FontWeight.Bold)
                        Text("Ring & vibrate even when minimized", fontSize = 11.sp, color = MutedColor)
                    }
                    Switch(checked = bgMonitorOn, onCheckedChange = onToggleBgMonitor)
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text("Cloud Push (ntfy.sh)", fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    Switch(checked = ntfyOn, onCheckedChange = { ntfyOn = it })
                }
                OutlinedTextField(
                    value = ntfyTopic,
                    onValueChange = { ntfyTopic = it },
                    label = { Text("ntfy Topic (4G Push)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(6.dp))
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "Gmail: ${if (state.smtpConfigured) state.smtpEmail else "Off"} • TG: ${if (state.telegramConfigured) "ON" else "Off"}",
                        fontSize = 11.sp, color = MutedColor
                    )
                    TextButton(onClick = { showBridges = !showBridges }) {
                        Text(if (showBridges) "Hide Bridges" else "Email / Bridges", fontSize = 11.sp)
                    }
                }
                if (showBridges) {
                    OutlinedTextField(value = smtpEmail, onValueChange = { smtpEmail = it }, label = { Text("Sender Gmail") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(4.dp))
                    OutlinedTextField(value = smtpPass, onValueChange = { smtpPass = it }, label = { Text("Gmail App Password (blank keeps saved)") }, visualTransformation = PasswordVisualTransformation(), singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(4.dp))
                    OutlinedTextField(value = tgTok, onValueChange = { tgTok = it }, label = { Text("Telegram Bot Token (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(4.dp))
                    OutlinedTextField(value = tgChat, onValueChange = { tgChat = it }, label = { Text("Telegram Chat ID (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(4.dp))
                    OutlinedTextField(value = waKey, onValueChange = { waKey = it }, label = { Text("CallMeBot WhatsApp Key (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(4.dp))
                    OutlinedTextField(value = hookUrl, onValueChange = { hookUrl = it }, label = { Text("Webhook URL (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus())
                    Spacer(Modifier.height(6.dp))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            onSaveNotificationSettings(
                                cgPhone, ntfyTopic, ntfyOn, state.callsEnabled,
                                smtpEmail, smtpPass, "", "", "", tgTok, tgChat, waKey, hookUrl
                            )
                            smtpPass = ""
                        },
                        modifier = Modifier.weight(1f)
                    ) { Text("Save Alerts", fontSize = 12.sp) }
                    OutlinedButton(
                        onClick = {
                            val u = state.ntfyUrl.ifBlank { "https://ntfy.sh/${ntfyTopic.trim()}" }
                            if (ntfyTopic.isNotBlank()) {
                                runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u))) }
                            }
                        },
                        modifier = Modifier.weight(1f)
                    ) { Text("Open ntfy", fontSize = 12.sp) }
                }
                Spacer(Modifier.height(6.dp))
                Button(
                    enabled = !busy,
                    colors = ButtonDefaults.buttonColors(containerColor = GreenOk),
                    onClick = onTestMobileAlerts,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(if (busy) "Sending Test..." else "Test Caregiver Alerts (Push / Email)")
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("CHANGE PASSWORD (FIREBASE DB)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Spacer(Modifier.height(6.dp))
                OutlinedTextField(
                    value = currPw,
                    onValueChange = { currPw = it },
                    label = { Text("Current Password *") },
                    visualTransformation = PasswordVisualTransformation(),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = newPw,
                        onValueChange = { newPw = it },
                        label = { Text("New * (min 4)") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                    )
                    OutlinedTextField(
                        value = repPw,
                        onValueChange = { repPw = it },
                        label = { Text("Confirm *") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        modifier = Modifier.weight(1f).bringIntoViewOnFocus()
                    )
                }
                Spacer(Modifier.height(8.dp))
                Button(
                    enabled = !busy,
                    onClick = {
                        onChangePassword(currPw, newPw, repPw) {
                            currPw = ""
                            newPw = ""
                            repPw = ""
                        }
                    },
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(if (busy) "Updating..." else "Update Password in Firebase DB")
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("1:1 PATIENT PROFILE (FIREBASE)", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Spacer(Modifier.height(6.dp))
                OutlinedTextField(
                    value = patName,
                    onValueChange = { patName = it },
                    label = { Text("Patient Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = patAge,
                        onValueChange = { patAge = it },
                        label = { Text("Age") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        singleLine = true,
                        modifier = Modifier.weight(0.7f).bringIntoViewOnFocus()
                    )
                    OutlinedTextField(
                        value = patLang,
                        onValueChange = { patLang = it },
                        label = { Text("Language") },
                        singleLine = true,
                        modifier = Modifier.weight(1.3f).bringIntoViewOnFocus()
                    )
                }
                Spacer(Modifier.height(10.dp))
                Button(onClick = { onSaveProfile(patName, patAge.toIntOrNull() ?: 0, patLang) }, modifier = Modifier.fillMaxWidth()) {
                    Text("Save Patient Profile to Firebase DB")
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("DIAGNOSTICS & CHANNEL STATUS", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Spacer(Modifier.height(6.dp))
                Text("Firebase: ${state.fbStatus}", fontSize = 12.sp, fontWeight = FontWeight.Bold, color = if (state.fbConnected) GreenOk else UrgentRed)
                Text("Notifications Synced: ${state.fbNotifCount} • Patient Ops: ${state.fbOpsCount}", fontSize = 12.sp, color = MutedColor)
                Text("Eye Status: ${state.eyeStatus} • Calibrated: ${state.calibrated}", fontSize = 12.sp, color = MutedColor)
                state.pushStatus.forEach { (k, v) ->
                    Text("$k: $v", fontSize = 12.sp, color = InkColor)
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(12.dp)) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text("CONNECTION & SESSION", fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, color = NavyAccent)
                Spacer(Modifier.height(6.dp))
                OutlinedTextField(
                    value = urlInput,
                    onValueChange = { urlInput = it },
                    label = { Text("Patient Server URL") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().bringIntoViewOnFocus()
                )
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = { urlInput = "http://10.0.2.2:5000"; onServerUrlSave(urlInput) }) { Text("Emulator", fontSize = 11.sp) }
                    OutlinedButton(onClick = { urlInput = "http://192.168.1.4:5000"; onServerUrlSave(urlInput) }) { Text("Wi-Fi LAN", fontSize = 11.sp) }
                    Button(onClick = { onServerUrlSave(urlInput) }) { Text("Apply", fontSize = 11.sp) }
                }
                Spacer(Modifier.height(10.dp))
                Button(
                    onClick = onLock,
                    colors = ButtonDefaults.buttonColors(containerColor = UrgentRed),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text("Lock Caregiver App")
                }
            }
        }
    }
}

private fun parseTimeTo12h(raw: String): Triple<String, String, String> {
    val s = raw.trim().uppercase(Locale.US)
    val isPm = s.endsWith("PM")
    val isAm = s.endsWith("AM")
    val clean = if (isPm || isAm) s.dropLast(2).trim() else s
    val parts = clean.split(":")
    var hh = parts.getOrNull(0)?.toIntOrNull() ?: 9
    var mm = parts.getOrNull(1)?.toIntOrNull() ?: 0
    val ap = when {
        isPm -> "PM"
        isAm -> "AM"
        hh >= 12 -> "PM"
        else -> "AM"
    }
    if (!isPm && !isAm) {
        hh %= 12
        if (hh == 0) hh = 12
    } else if (hh < 1 || hh > 12) {
        hh = 9
    }
    if (mm !in 0..59) mm = 0
    return Triple(String.format(Locale.US, "%02d", hh), String.format(Locale.US, "%02d", mm), ap)
}

private fun format12hTimeOrNull(hourStr: String, minStr: String, amPm: String): String? {
    val hh = hourStr.trim().toIntOrNull() ?: return null
    val mm = minStr.trim().toIntOrNull() ?: return null
    if (hh !in 1..12 || mm !in 0..59) return null
    val ap = if (amPm.equals("PM", ignoreCase = true)) "PM" else "AM"
    return String.format(Locale.US, "%02d:%02d %s", hh, mm, ap)
}

@Composable
private fun MedTimeAmPmRow(
    hour: String,
    onHour: (String) -> Unit,
    minute: String,
    onMinute: (String) -> Unit,
    amPm: String,
    onAmPm: (String) -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        OutlinedTextField(
            value = hour,
            onValueChange = onHour,
            label = { Text("Hr") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            singleLine = true,
            modifier = Modifier.weight(0.7f).bringIntoViewOnFocus()
        )
        OutlinedTextField(
            value = minute,
            onValueChange = onMinute,
            label = { Text("Min") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            singleLine = true,
            modifier = Modifier.weight(0.7f).bringIntoViewOnFocus()
        )
        SingleChoiceSegmentedButtonRow(modifier = Modifier.weight(1.3f)) {
            listOf("AM", "PM").forEachIndexed { idx, opt ->
                SegmentedButton(
                    selected = amPm.equals(opt, ignoreCase = true),
                    onClick = { onAmPm(opt) },
                    shape = SegmentedButtonDefaults.itemShape(idx, 2)
                ) {
                    Text(opt, fontSize = 11.sp, fontWeight = FontWeight.Bold, maxLines = 1)
                }
            }
        }
    }
}

private fun formatEpoch(sec: Long): String {
    if (sec <= 0L) return "-"
    return runCatching {
        SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date(sec * 1000L))
    }.getOrDefault("-")
}

@Preview(showBackground = true)
@Composable
fun AuthScreenPreview() {
    MaterialTheme {
        AuthGateContent(
            state = AacState(
                connected = true,
                fbConnected = true,
                caregiver = CaregiverInfo(name = "arun", email = "g69391088@gmail.com")
            ),
            serverUrl = "http://10.0.2.2:5000",
            authError = "",
            authSuccess = "",
            busy = false,
            onServerUrlSave = {},
            onTabSwitch = {},
            onLogin = { _, _ -> },
            onRegister = { _, _, _, _, _, _, _ -> },
            onForgot = { _, _, _ -> },
            onResetCode = { _, _, _, _, _ -> }
        )
    }
}

@Preview(showBackground = true)
@Composable
fun CaregiverDashboardPreview() {
    MaterialTheme {
        CaregiverDashboardContent(
            state = AacState(
                connected = true,
                fbConnected = true,
                cgUnlocked = true,
                patientName = "Gamer",
                caregiver = CaregiverInfo(name = "arun", email = "g69391088@gmail.com"),
                caregiverPhone = "+91 9744124028",
                messages = listOf(
                    AacMessage(id = 1, ts = 1796366595.0, text = "Call Mom (+919744124028)", urgent = false, call = true, via = "eyes")
                ),
                familyMembers = listOf(
                    FamilyMember(id = "fam_1", name = "Mom", relation = "Mother", phone = "+919744124028")
                ),
                devices = RoomDevices(light1 = true, fan = true)
            ),
            operations = listOf(
                PatientOperation(opId = "1", operationType = "call_family", detail = "Call Mom (+919744124028)", source = "eyes", timestamp = 1796366595L)
            ),
            phoneBle = PhoneBleState(),
            serverUrl = "http://10.0.2.2:5000",
            voiceEnabled = true,
            bgMonitorOn = true,
            busy = false,
            banner = null,
            onDismissBanner = {},
            onToggleVoice = {},
            onToggleBgMonitor = {},
            onLock = {},
            onAckAll = {},
            onClearMessages = {},
            onSpeakLast = {},
            onSendReply = {},
            onRefreshOps = {},
            onAddFamily = { _, _, _ -> },
            onUpdateFamily = { _, _, _, _, _ -> },
            onToggleFamily = { _, _ -> },
            onDeleteFamily = {},
            onSetCallsEnabled = {},
            onHandleCall = {},
            onClearCalls = {},
            onToggleDevice = {},
            onTurnAllDevicesOff = {},
            onConnectPcSmartHome = {},
            onDisconnectPcSmartHome = {},
            onConnectPhoneSmartHome = {},
            onDisconnectPhoneSmartHome = {},
            onToggleMode = {},
            onToggleEyeControl = {},
            onSetDwell = {},
            onSetTtsRate = {},
            onSetSmoothing = {},
            onSetConfirmFrames = {},
            onToggleClahe = {},
            onCalibrate = {},
            onVerifyAccuracy = {},
            onRecentre = {},
            onLockPatient = {},
            onUnlockPatient = {},
            onTestPcTts = {},
            onTestSiren = {},
            onAddMed = { _, _, _ -> },
            onUpdateMed = { _, _, _, _, _ -> },
            onToggleMed = {},
            onDeleteMed = {},
            onSaveProfile = { _, _, _ -> },
            onSaveCaregiverProfile = { _, _ -> },
            onSaveNotificationSettings = { _, _, _, _, _, _, _, _, _, _, _, _, _ -> },
            onChangePassword = { _, _, _, _ -> },
            onTestMobileAlerts = {},
            onServerUrlSave = {}
        )
    }
}
