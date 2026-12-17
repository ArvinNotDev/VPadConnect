package com.arvinnotdev.vpadconnect_mobile

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.content.ComponentName
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Surface
import android.view.WindowManager
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.android.FlutterActivity
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity(), SensorEventListener {
    private val methodChannelName = "com.arvinnotdev.vpadconnect/motion"
    private val eventChannelName = "com.arvinnotdev.vpadconnect/gravity"
    private var gravityEvents: EventChannel.EventSink? = null
    private var gravitySensor: Sensor? = null
    private var gravityListening = false
    private lateinit var sensorManager: SensorManager
    private var connectionChannel: MethodChannel? = null
    private var pendingDisconnectRequest = false
    private var pendingNavigationRequest: Int? = null
    private var notificationPermissionResult: MethodChannel.Result? = null
    private val notificationPermissionRequestCode = 7303

    private val connectionPreferences by lazy {
        getSharedPreferences("vpadconnect_connection", Context.MODE_PRIVATE)
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        sensorManager = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        gravitySensor = sensorManager.getDefaultSensor(Sensor.TYPE_GRAVITY)

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, methodChannelName)
            .setMethodCallHandler { call, result ->
                if (call.method == "displayRotationDegrees") {
                    result.success(displayRotationDegrees())
                } else {
                    result.notImplemented()
                }
            }

        connectionChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "com.arvinnotdev.vpadconnect/connection",
        ).also { channel ->
            channel.setMethodCallHandler { call, result ->
                when (call.method) {
                    "start", "update" -> {
                        val pcName = call.argument<String>("pcName") ?: "Windows PC"
                        val status = call.argument<String>("status") ?: "Connected"
                        try {
                            startConnectionService(pcName, status, call.method == "start", call)
                            result.success(null)
                        } catch (error: SecurityException) {
                            result.error("FOREGROUND_SERVICE_DENIED", error.message, null)
                        } catch (error: Exception) {
                            result.error("FOREGROUND_SERVICE_FAILED", error.message, null)
                        }
                    }
                    "stop" -> {
                        val stopIntent = Intent(this, ConnectionForegroundService::class.java).apply {
                            action = ConnectionForegroundService.ACTION_STOP
                        }
                        startService(stopIntent)
                        result.success(null)
                    }
                    "getBackgroundTimeout" -> {
                        result.success(connectionPreferences.getInt("background_timeout_minutes", 5))
                    }
                    "setBackgroundTimeout" -> {
                        val minutes = call.argument<Int>("minutes")
                        if (minutes == null || minutes !in setOf(1, 5, 15, 30)) {
                            result.error("INVALID_TIMEOUT", "Unsupported background timeout.", null)
                        } else {
                            connectionPreferences.edit().putInt("background_timeout_minutes", minutes).apply()
                            result.success(null)
                        }
                    }
                    "consumeDisconnectRequest" -> {
                        val pending = pendingDisconnectRequest
                        pendingDisconnectRequest = false
                        result.success(pending)
                    }
                    "consumeNavigationRequest" -> {
                        val pending = pendingNavigationRequest
                        pendingNavigationRequest = null
                        result.success(pending)
                    }
                    "isPostNotificationsPermissionGranted" ->
                        result.success(hasPostNotificationsPermission())
                    "requestPostNotificationsPermission" ->
                        requestPostNotificationsPermission(result)
                    "openAppNotificationSettings" -> openAppNotificationSettings(result)
                    "isNotificationAccessEnabled" -> result.success(isNotificationAccessEnabled())
                    "isNotificationListenerConnected" ->
                        result.success(VPadNotificationListenerService.listenerConnected)
                    "requestNotificationListenerRebind" ->
                        result.success(requestNotificationListenerRebind())
                    "openNotificationAccessSettings" -> {
                        if (isNotificationAccessEnabled()) {
                            requestNotificationListenerRebind()
                            result.success(null)
                        } else {
                            try {
                                startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                                result.success(null)
                            } catch (error: ActivityNotFoundException) {
                                result.error(
                                    "NOTIFICATION_SETTINGS_UNAVAILABLE",
                                    "Android notification access settings could not be opened.",
                                    null,
                                )
                            } catch (error: SecurityException) {
                                result.error(
                                    "NOTIFICATION_SETTINGS_DENIED",
                                    error.message,
                                    null,
                                )
                            }
                        }
                    }
                    "getMirrorNotificationsEnabled" ->
                        result.success(connectionPreferences.getBoolean("mirror_notifications", false))
                    "setMirrorNotificationsEnabled" -> {
                        val enabled = call.argument<Boolean>("enabled") ?: false
                        connectionPreferences.edit().putBoolean("mirror_notifications", enabled).apply()
                        result.success(null)
                    }
                    "getClipboardSyncEnabled" ->
                        result.success(connectionPreferences.getBoolean("clipboard_sync_enabled", false))
                    "setClipboardSyncEnabled" -> {
                        val enabled = call.argument<Boolean>("enabled") ?: false
                        connectionPreferences.edit().putBoolean("clipboard_sync_enabled", enabled).apply()
                        result.success(null)
                    }
                    "getPhoneBatterySharingEnabled" ->
                        result.success(connectionPreferences.getBoolean("phone_battery_enabled", false))
                    "setPhoneBatterySharingEnabled" -> {
                        val enabled = call.argument<Boolean>("enabled") ?: false
                        connectionPreferences.edit().putBoolean("phone_battery_enabled", enabled).apply()
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            }
        }
        handleDisconnectIntent(intent)
        handleNavigationIntent(intent)

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "com.arvinnotdev.vpadconnect/dock")
            .setMethodCallHandler { call, result ->
                if (call.method == "setKeepScreenOn") {
                    val enabled = call.argument<Boolean>("enabled") ?: false
                    if (enabled) {
                        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    } else {
                        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    }
                    result.success(null)
                } else {
                    result.notImplemented()
                }
            }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "com.arvinnotdev.vpadconnect/external"
        ).setMethodCallHandler { call, result ->
            if (call.method != "openUrl") {
                result.notImplemented()
                return@setMethodCallHandler
            }
            val url = call.argument<String>("url")
            val allowedUrls = setOf(
                "https://github.com/ArvinNotDev/VPadConnect",
                "https://github.com/ArvinNotDev/VPadConnect/releases/latest",
                "https://reymit.ir/arvinnotdev"
            )
            if (url !in allowedUrls) {
                result.error("INVALID_URL", "This external URL is not allowed.", null)
                return@setMethodCallHandler
            }
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                result.success(null)
            } catch (error: ActivityNotFoundException) {
                result.error("NO_BROWSER", "No app can open this link.", null)
            }
        }

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, eventChannelName)
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    gravityEvents = events
                    gravityListening = true
                    val sensor = gravitySensor
                    if (sensor == null) {
                        events?.error("SENSOR_UNAVAILABLE", "Android gravity sensor is unavailable", null)
                        return
                    }
                    sensorManager.registerListener(
                        this@MainActivity,
                        sensor,
                        SensorManager.SENSOR_DELAY_GAME,
                    )
                }

                override fun onCancel(arguments: Any?) {
                    gravityEvents = null
                    gravityListening = false
                    sensorManager.unregisterListener(this@MainActivity)
                }
            })
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleDisconnectIntent(intent)
        handleNavigationIntent(intent)
    }

    private fun handleDisconnectIntent(source: Intent?) {
        if (source?.action != ConnectionForegroundService.ACTION_DISCONNECT_REQUESTED) return
        pendingDisconnectRequest = true
        source.action = null
        Handler(Looper.getMainLooper()).post {
            connectionChannel?.invokeMethod("disconnectRequested", null)
        }
    }

    private fun handleNavigationIntent(source: Intent?) {
        if (source?.action != ConnectionForegroundService.ACTION_NAVIGATE) return
        val tab = source.getIntExtra(ConnectionForegroundService.EXTRA_NAVIGATION_TAB, 0)
        if (tab !in 0..5) return
        pendingNavigationRequest = tab
        source.action = null
        Handler(Looper.getMainLooper()).post {
            connectionChannel?.invokeMethod("navigateToTab", tab)
        }
    }

    private fun hasPostNotificationsPermission(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED

    private fun requestPostNotificationsPermission(result: MethodChannel.Result) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            hasPostNotificationsPermission()
        ) {
            result.success(true)
            return
        }
        if (notificationPermissionResult != null) {
            result.error(
                "NOTIFICATION_PERMISSION_REQUEST_IN_PROGRESS",
                "A notification permission request is already in progress.",
                null,
            )
            return
        }

        notificationPermissionResult = result
        try {
            requestPermissions(
                arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                notificationPermissionRequestCode,
            )
        } catch (error: Exception) {
            notificationPermissionResult = null
            result.error(
                "NOTIFICATION_PERMISSION_REQUEST_FAILED",
                error.message ?: "Android could not request notification permission.",
                null,
            )
        }
    }

    private fun openAppNotificationSettings(result: MethodChannel.Result) {
        try {
            val settingsIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
                    putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
                }
            } else {
                Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:$packageName"),
                )
            }
            startActivity(settingsIntent)
            result.success(null)
        } catch (error: ActivityNotFoundException) {
            result.error(
                "APP_NOTIFICATION_SETTINGS_UNAVAILABLE",
                "Android app notification settings could not be opened.",
                null,
            )
        } catch (error: SecurityException) {
            result.error(
                "APP_NOTIFICATION_SETTINGS_DENIED",
                error.message,
                null,
            )
        }
    }

    private fun isNotificationAccessEnabled(): Boolean {
        val enabled = Settings.Secure.getString(
            contentResolver,
            "enabled_notification_listeners",
        ) ?: return false
        val expected = ComponentName(this, VPadNotificationListenerService::class.java)
        return enabled.split(':').any { ComponentName.unflattenFromString(it) == expected }
    }

    private fun requestNotificationListenerRebind(): Boolean {
        if (!isNotificationAccessEnabled()) return false
        if (VPadNotificationListenerService.listenerConnected) return true
        return try {
            NotificationListenerService.requestRebind(
                ComponentName(this, VPadNotificationListenerService::class.java),
            )
            true
        } catch (_: SecurityException) {
            false
        } catch (_: IllegalStateException) {
            false
        }
    }

    private fun startConnectionService(
        pcName: String,
        status: String,
        isStart: Boolean,
        call: io.flutter.plugin.common.MethodCall,
    ) {
        val serviceIntent = Intent(this, ConnectionForegroundService::class.java).apply {
            action = if (isStart) ConnectionForegroundService.ACTION_START
                else ConnectionForegroundService.ACTION_UPDATE
            putExtra(ConnectionForegroundService.EXTRA_PC_NAME, pcName.take(80))
            putExtra(ConnectionForegroundService.EXTRA_STATUS, status.take(32))
            putExtra(ConnectionForegroundService.EXTRA_PC_HOST, call.argument<String>("pcHost") ?: "")
            putExtra(ConnectionForegroundService.EXTRA_PC_PORT, call.argument<Int>("pcPort") ?: 8765)
            putExtra(ConnectionForegroundService.EXTRA_TOKEN, call.argument<String>("token") ?: "")
            putExtra(ConnectionForegroundService.EXTRA_FINGERPRINT, call.argument<String>("fingerprint") ?: "")
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            startForegroundService(serviceIntent)
        } else {
            startService(serviceIntent)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == notificationPermissionRequestCode) {
            val granted = hasPostNotificationsPermission()
            val pendingResult = notificationPermissionResult
            notificationPermissionResult = null
            pendingResult?.success(granted)
        }
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (event.sensor.type != Sensor.TYPE_GRAVITY) return
        gravityEvents?.success(
            mapOf(
                "x" to event.values[0].toDouble(),
                "y" to event.values[1].toDouble(),
                "z" to event.values[2].toDouble(),
                "rotation" to displayRotationDegrees(),
                "timestampNs" to event.timestamp,
            ),
        )
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    override fun onPause() {
        sensorManager.unregisterListener(this)
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        if (gravityListening) {
            gravitySensor?.let {
                sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME)
            }
        }
    }

    private fun displayRotationDegrees(): Int {
        val rotation = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            display?.rotation ?: Surface.ROTATION_0
        } else {
            @Suppress("DEPRECATION")
            windowManager.defaultDisplay.rotation
        }
        return when (rotation) {
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            Surface.ROTATION_270 -> 270
            else -> 0
        }
    }
}
