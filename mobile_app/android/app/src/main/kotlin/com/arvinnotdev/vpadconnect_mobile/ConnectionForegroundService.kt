package com.arvinnotdev.vpadconnect_mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.net.wifi.WifiManager
import java.util.concurrent.Executors

/** Holds the active, user-visible PC session while the Android UI is backgrounded. */
class ConnectionForegroundService : Service() {
    companion object {
        const val ACTION_START = "com.arvinnotdev.vpadconnect.connection.START"
        const val ACTION_UPDATE = "com.arvinnotdev.vpadconnect.connection.UPDATE"
        const val ACTION_STOP = "com.arvinnotdev.vpadconnect.connection.STOP"
        const val ACTION_DISCONNECT_REQUESTED = "com.arvinnotdev.vpadconnect.connection.DISCONNECT"
        const val ACTION_NAVIGATE = "com.arvinnotdev.vpadconnect.connection.NAVIGATE"

        const val EXTRA_PC_NAME = "pc_name"
        const val EXTRA_STATUS = "connection_status"
        const val EXTRA_PC_HOST = "pc_host"
        const val EXTRA_PC_PORT = "pc_port"
        const val EXTRA_TOKEN = "pc_token"
        const val EXTRA_FINGERPRINT = "pc_fingerprint"
        const val EXTRA_NAVIGATION_TAB = "navigation_tab"

        private const val CHANNEL_ID = "vpadconnect_connection"
        private const val NOTIFICATION_ID = 7301
    }

    private val preferences by lazy {
        getSharedPreferences("vpadconnect_connection", Context.MODE_PRIVATE)
    }
    private val handler = Handler(Looper.getMainLooper())
    private val batteryWorker = Executors.newSingleThreadExecutor()
    private var pcName = "Windows PC"
    private var connectionStatus = "Connected"
    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null

    private val batteryUpdate = object : Runnable {
        override fun run() {
            if (preferences.getBoolean("connection_active", false) &&
                preferences.getBoolean("phone_battery_enabled", false)) {
                batteryWorker.execute { sendBatteryStatus() }
            }
            handler.postDelayed(this, 60_000L)
        }
    }

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                connectionStatus = "Disconnecting"
                startVisibleForeground()
                stopConnection(startId)
                return START_NOT_STICKY
            }
            ACTION_START, ACTION_UPDATE -> {
                pcName = intent.getStringExtra(EXTRA_PC_NAME)?.take(80)?.ifBlank { null } ?: pcName
                connectionStatus = intent.getStringExtra(EXTRA_STATUS)?.take(32)?.ifBlank { null } ?: connectionStatus
                try {
                    CompanionCredentialStore.save(
                        applicationContext,
                        intent.getStringExtra(EXTRA_PC_HOST).orEmpty(),
                        intent.getIntExtra(EXTRA_PC_PORT, 8765),
                        intent.getStringExtra(EXTRA_TOKEN).orEmpty(),
                        intent.getStringExtra(EXTRA_FINGERPRINT).orEmpty(),
                    )
                    val persisted = preferences.edit()
                        .putBoolean("connection_active", true)
                        .putString(EXTRA_PC_NAME, pcName)
                        .remove(EXTRA_PC_HOST)
                        .remove(EXTRA_PC_PORT)
                        .remove(EXTRA_TOKEN)
                        .remove(EXTRA_FINGERPRINT)
                        .commit()
                    check(persisted) { "Could not persist connection state" }
                } catch (_: Exception) {
                    preferences.edit().putBoolean("connection_active", false).commit()
                    CompanionCredentialStore.clear(applicationContext)
                    stopSelf(startId)
                    return START_NOT_STICKY
                }
            }
            null -> {
                if (!preferences.getBoolean("connection_active", false)) return START_NOT_STICKY
                if (CompanionCredentialStore.load(applicationContext) == null) {
                    preferences.edit().putBoolean("connection_active", false).commit()
                    CompanionCredentialStore.clear(applicationContext)
                    return START_NOT_STICKY
                }
                pcName = preferences.getString(EXTRA_PC_NAME, pcName).orEmpty().ifBlank { "Windows PC" }
                connectionStatus = "Reconnecting"
            }
            else -> return START_NOT_STICKY
        }

        startVisibleForeground()
        acquireConnectionLocks()
        handler.removeCallbacks(batteryUpdate)
        handler.postDelayed(batteryUpdate, 5_000L)
        return START_STICKY
    }

    private fun acquireConnectionLocks() {
        try {
            val powerManager = getSystemService(PowerManager::class.java)
            if (wakeLock?.isHeld != true) {
                wakeLock = powerManager.newWakeLock(
                    PowerManager.PARTIAL_WAKE_LOCK,
                    "VPadConnect:Connection",
                ).apply { setReferenceCounted(false); acquire() }
            }
        } catch (_: Exception) {
        }

        try {
            val manager = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            if (wifiLock?.isHeld != true) {
                val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                } else {
                    @Suppress("DEPRECATION")
                    WifiManager.WIFI_MODE_FULL_HIGH_PERF
                }
                wifiLock = manager.createWifiLock(mode, "VPadConnect:Connection").apply {
                    setReferenceCounted(false)
                    acquire()
                }
            }
        } catch (_: Exception) {
        }
    }

    private fun releaseConnectionLocks() {
        handler.removeCallbacks(batteryUpdate)
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: Exception) {
        }
        try {
            if (wifiLock?.isHeld == true) wifiLock?.release()
        } catch (_: Exception) {
        }
        wakeLock = null
        wifiLock = null
    }

    private fun sendBatteryStatus() {
        val batteryManager = getSystemService(BatteryManager::class.java)
        val level = batteryManager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        if (level !in 0..100) return
        val batteryIntent = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val status = batteryIntent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL
        CompanionTransport.postJson(
            applicationContext,
            "/api/mobile/status",
            mapOf("battery_percent" to level, "charging" to charging),
        )
    }

    private fun startVisibleForeground() {
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    @Suppress("DEPRECATION")
    private fun buildNotification(): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val openPendingIntent = PendingIntent.getActivity(
            this, 7301, openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            Notification.Builder(this)
        }
        builder
            .setSmallIcon(R.drawable.ic_stat_vpadconnect)
            .setContentTitle("VPadConnect · $pcName")
            .setContentText(connectionStatus)
            .setStyle(Notification.BigTextStyle().bigText(
                "$connectionStatus — active connection to $pcName. Use the actions to navigate or disconnect.",
            ))
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(openPendingIntent)

        val disconnectIntent = Intent(this, ConnectionForegroundService::class.java).apply {
            action = ACTION_STOP
        }
        val disconnectPendingIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            PendingIntent.getForegroundService(
                this, 7302, disconnectIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        } else {
            PendingIntent.getService(
                this, 7302, disconnectIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }
        builder.addAction(
            Notification.Action.Builder(
                android.graphics.drawable.Icon.createWithResource(this, android.R.drawable.ic_menu_close_clear_cancel),
                "Disconnect",
                disconnectPendingIntent,
            ).build(),
        )

        // Android displays at most three standard notification actions.
        // Keep Disconnect visible and reserve the other two for the main control areas.
        addNavigationAction(builder, "Gamepad", android.R.drawable.ic_media_play, 1, 7311)
        addNavigationAction(builder, "PC Remote", android.R.drawable.ic_menu_manage, 3, 7313)
        return builder.build()
    }

    private fun addNavigationAction(
        builder: Notification.Builder,
        label: String,
        iconResource: Int,
        tab: Int,
        requestCode: Int,
    ) {
        val intent = Intent(this, MainActivity::class.java).apply {
            action = ACTION_NAVIGATE
            putExtra(EXTRA_NAVIGATION_TAB, tab)
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            this, requestCode, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        builder.addAction(
            Notification.Action.Builder(
                android.graphics.drawable.Icon.createWithResource(this, iconResource),
                label,
                pendingIntent,
            ).build(),
        )
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Active PC connection",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Persistent controls for an active VPadConnect PC connection."
            enableLights(false)
            enableVibration(false)
            lightColor = Color.CYAN
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    private fun stopConnection(startId: Int? = null) {
        try {
            batteryWorker.execute {
                // Close the authenticated desktop session before clearing its
                // encrypted credentials. This also handles a cold notification action.
                CompanionTransport.postJson(
                    applicationContext,
                    "/api/disconnect",
                    emptyMap<String, Any>(),
                )
                preferences.edit()
                    .putBoolean("connection_active", false)
                    .remove(EXTRA_PC_HOST)
                    .remove(EXTRA_PC_PORT)
                    .remove(EXTRA_TOKEN)
                    .remove(EXTRA_FINGERPRINT)
                    .commit()
                CompanionCredentialStore.clear(applicationContext)
                handler.post {
                    releaseConnectionLocks()
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    if (startId == null) stopSelf() else stopSelf(startId)
                }
            }
        } catch (_: java.util.concurrent.RejectedExecutionException) {
            preferences.edit()
                .putBoolean("connection_active", false)
                .remove(EXTRA_PC_HOST)
                .remove(EXTRA_PC_PORT)
                .remove(EXTRA_TOKEN)
                .remove(EXTRA_FINGERPRINT)
                .commit()
            CompanionCredentialStore.clear(applicationContext)
            releaseConnectionLocks()
            stopForeground(STOP_FOREGROUND_REMOVE)
            if (startId == null) stopSelf() else stopSelf(startId)
        }
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        stopConnection()
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        // A system-initiated recreation keeps the encrypted session state intact.
        // Explicit disconnect and user task removal clear it before this callback.
        releaseConnectionLocks()
        batteryWorker.shutdownNow()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
