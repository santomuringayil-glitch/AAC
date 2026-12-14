package com.etaac.caregiver

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.*
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.UUID

data class PhoneBleState(
    val available: Boolean = false,
    val enabled: Boolean = false,
    val scanning: Boolean = false,
    val connected: Boolean = false,
    val deviceName: String = "AAC-Room",
    val statusText: String = "Phone BT disconnected"
)

class SmartHomeBleManager(private val context: Context) {
    companion object {
        val SERVICE_UUID: UUID = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        val RX_UUID: UUID = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
    }

    private val handler = Handler(Looper.getMainLooper())
    private val btManager = context.getSystemService(BluetoothManager::class.java)
    private val adapter: BluetoothAdapter? get() = btManager?.adapter

    private val _state = MutableStateFlow(initialState())
    val state: StateFlow<PhoneBleState> = _state.asStateFlow()

    private var scanner: BluetoothLeScanner? = null
    private var gatt: BluetoothGatt? = null
    private var rxChar: BluetoothGattCharacteristic? = null
    private var targetName: String = "AAC-Room"
    private var scanTimeoutRunnable: Runnable? = null

    private var actualDevices = RoomDevices()

    private fun initialState(): PhoneBleState {
        val ad = adapter
        return when {
            ad == null -> PhoneBleState(available = false, enabled = false, statusText = "No BLE radio on this device (use PC Bridge)")
            !ad.isEnabled -> PhoneBleState(available = true, enabled = false, statusText = "Turn ON Phone Bluetooth to connect")
            else -> PhoneBleState(available = true, enabled = true, statusText = "Ready (tap Phone BT to connect AAC-Room)")
        }
    }

    fun hasBlePermissions(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            context.checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED &&
                context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED
        } else {
            context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        }
    }

    @SuppressLint("MissingPermission")
    fun connect(name: String, initialDesired: RoomDevices = RoomDevices()) {
        targetName = name.trim().ifBlank { "AAC-Room" }
        val ad = adapter
        if (ad == null) {
            _state.value = PhoneBleState(available = false, enabled = false, deviceName = targetName, statusText = "No Bluetooth hardware here (using PC Bridge)")
            return
        }
        if (!ad.isEnabled) {
            _state.value = PhoneBleState(available = true, enabled = false, deviceName = targetName, statusText = "Phone Bluetooth is OFF — turn it ON first")
            return
        }
        if (!hasBlePermissions()) {
            _state.value = PhoneBleState(available = true, enabled = true, deviceName = targetName, statusText = "Bluetooth permission needed")
            return
        }
        disconnect()
        actualDevices = RoomDevices()
        val sc = ad.bluetoothLeScanner
        if (sc == null) {
            _state.value = PhoneBleState(available = true, enabled = false, deviceName = targetName, statusText = "BLE scanner unavailable")
            return
        }
        scanner = sc
        _state.value = PhoneBleState(
            available = true,
            enabled = true,
            scanning = true,
            connected = false,
            deviceName = targetName,
            statusText = "Scanning for '$targetName'..."
        )
        runCatching {
            val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
            sc.startScan(null, settings, scanCallback)
            val stopRun = Runnable {
                stopScanOnly()
                if (!_state.value.connected) {
                    _state.value = _state.value.copy(
                        scanning = false,
                        statusText = "'$targetName' not found nearby (keep ESP32 powered)"
                    )
                }
            }
            scanTimeoutRunnable = stopRun
            handler.postDelayed(stopRun, 8000L)
        }.onFailure { err ->
            _state.value = _state.value.copy(scanning = false, statusText = "BT scan error: ${err.message ?: "failed"}")
        }
        // Store desired snapshot to replay after connecting if needed
        pendingDesired = initialDesired
    }

    private var pendingDesired: RoomDevices? = null

    @SuppressLint("MissingPermission")
    private fun stopScanOnly() {
        scanTimeoutRunnable?.let { handler.removeCallbacks(it) }
        scanTimeoutRunnable = null
        runCatching { scanner?.stopScan(scanCallback) }
    }

    private val scanCallback = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val dev = result.device ?: return
            val nm = runCatching { dev.name }.getOrNull().orEmpty()
            val scanUuids = result.scanRecord?.serviceUuids?.map { it.uuid } ?: emptyList()
            val matches = nm.equals(targetName, ignoreCase = true) || SERVICE_UUID in scanUuids
            if (!matches) return

            stopScanOnly()
            _state.value = _state.value.copy(scanning = false, statusText = "Connecting to ${nm.ifBlank { targetName }}...")
            val cb = gattCallback
            runCatching {
                gatt = dev.connectGatt(context, false, cb, BluetoothDevice.TRANSPORT_LE)
            }.onFailure { err ->
                _state.value = _state.value.copy(connected = false, statusText = "Connect error: ${err.message ?: "failed"}")
            }
        }

        override fun onScanFailed(errorCode: Int) {
            _state.value = _state.value.copy(scanning = false, statusText = "BT scan failed (code $errorCode)")
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        @SuppressLint("MissingPermission")
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                _state.value = _state.value.copy(connected = true, scanning = false, statusText = "Connected! Discovering Smart Home...")
                runCatching { g.discoverServices() }
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                rxChar = null
                runCatching { g.close() }
                if (gatt === g) gatt = null
                _state.value = _state.value.copy(connected = false, scanning = false, statusText = "Phone BT disconnected")
            }
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val svc = g.getService(SERVICE_UUID)
            val rx = svc?.getCharacteristic(RX_UUID)
            if (rx != null) {
                rxChar = rx
                actualDevices = RoomDevices()
                _state.value = _state.value.copy(connected = true, statusText = "Connected directly to $targetName")
                writeKey("0")
                pendingDesired?.let { want ->
                    handler.postDelayed({ syncToTarget(want) }, 120L)
                }
                pendingDesired = null
            } else {
                _state.value = _state.value.copy(connected = true, statusText = "Connected, UART service missing on device")
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun writeKey(key: String) {
        val g = gatt ?: return
        val ch = rxChar ?: return
        val bytes = key.toByteArray(Charsets.US_ASCII)
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                g.writeCharacteristic(ch, bytes, BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE)
            } else {
                @Suppress("DEPRECATION")
                ch.writeType = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
                @Suppress("DEPRECATION")
                ch.value = bytes
                @Suppress("DEPRECATION")
                g.writeCharacteristic(ch)
            }
        }
    }

    fun toggleDevice(dev: String, wantOn: Boolean) {
        if (!_state.value.connected || rxChar == null) return
        when (dev) {
            "light1", "light" -> {
                if (actualDevices.light1 != wantOn) {
                    writeKey("1")
                    actualDevices = actualDevices.copy(light1 = wantOn)
                }
            }
            "light2" -> {
                if (actualDevices.light2 != wantOn) {
                    writeKey("2")
                    actualDevices = actualDevices.copy(light2 = wantOn)
                }
            }
            "fan" -> {
                if (actualDevices.fan != wantOn) {
                    writeKey("3")
                    actualDevices = actualDevices.copy(fan = wantOn)
                }
            }
        }
    }

    fun syncToTarget(want: RoomDevices) {
        if (!_state.value.connected || rxChar == null) return
        toggleDevice("light1", want.light1)
        toggleDevice("light2", want.light2)
        toggleDevice("fan", want.fan)
    }

    fun sendAllOff() {
        if (!_state.value.connected || rxChar == null) return
        writeKey("0")
        actualDevices = RoomDevices()
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        stopScanOnly()
        rxChar = null
        runCatching {
            gatt?.disconnect()
            gatt?.close()
        }
        gatt = null
        val base = initialState()
        _state.value = _state.value.copy(
            available = base.available,
            enabled = base.enabled,
            scanning = false,
            connected = false,
            statusText = if (base.available) "Phone BT disconnected" else base.statusText
        )
    }
}
