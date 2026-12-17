package com.arvinnotdev.vpadconnect_mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.os.Build
import android.os.IBinder

/** Keeps an active, user-visible LAN companion session eligible to run in background. */
class ConnectionForegroundService : Service() {
    companion object {
        const val ACTION_START = "com.arvinnotdev.vpadconnect.connection.START"
        const val ACTION_UPDATE = "com.arvinnotdev.vpadconnect.connection.UPDATE"
        const val ACTION_STOP = "com.arvinnotdev.vpadconnect.connection.STOP"
        const val ACTION_DISCONNECT_REQUESTED =
            "com.arvinnotdev.vpadconnect.connection.DISCONNECT"

        const val EXTRA_PC_NAME = "pc_name"
        const val EXTRA_STATUS = "connection_status"

        private const val CHANNEL_ID = "vpadconnect_connection"
        private const val NOTIFICATION_ID = 7301
    }

    private var pcName = "Windows PC"
    private var connectionStatus = "Connected"

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf(startId)
                return START_NOT_STICKY
            }
            ACTION_START, ACTION_UPDATE, null -> {
                pcName = intent?.getStringExtra(EXTRA_PC_NAME)
                    ?.take(80)?.ifBlank { null } ?: pcName
                connectionStatus = intent?.getStringExtra(EXTRA_STATUS)
                    ?.take(32)?.ifBlank { null } ?: "Reconnecting"
                startVisibleForeground()
            }
            else -> return START_NOT_STICKY
        }
        // The live WebSocket is owned by the Flutter process. Do not leave a
        // misleading orphan notification if Android has killed that process.
        return START_NOT_STICKY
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
            this,
            7301,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val disconnectIntent = Intent(this, MainActivity::class.java).apply {
            action = ACTION_DISCONNECT_REQUESTED
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val disconnectPendingIntent = PendingIntent.getActivity(
            this,
            7302,
            disconnectIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            Notification.Builder(this)
        }

        return builder
            .setSmallIcon(R.drawable.ic_stat_vpadconnect)
            .setContentTitle("VPadConnect · $pcName")
            .setContentText(connectionStatus)
            .setStyle(
                Notification.BigTextStyle().bigText(
                    "$connectionStatus — connected to $pcName on your local network.",
                ),
            )
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(openPendingIntent)
            .addAction(
                android.R.drawable.ic_menu_close_clear_cancel,
                "Disconnect",
                disconnectPendingIntent,
            )
            .build()
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Active PC connection",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Shows the status of an active VPadConnect PC connection."
            enableLights(false)
            enableVibration(false)
            lightColor = Color.CYAN
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
