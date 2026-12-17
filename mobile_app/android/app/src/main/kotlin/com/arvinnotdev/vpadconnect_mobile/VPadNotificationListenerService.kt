package com.arvinnotdev.vpadconnect_mobile

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import java.util.concurrent.Executors

/** Mirrors notification text only after the user enables Android Notification Access. */
class VPadNotificationListenerService : NotificationListenerService() {
    private val worker = Executors.newSingleThreadExecutor()

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        val item = sbn ?: return
        val preferences = getSharedPreferences("vpadconnect_connection", MODE_PRIVATE)
        if (
            !preferences.getBoolean("connection_active", false) ||
            !preferences.getBoolean("mirror_notifications", false)
        ) return
        if (item.packageName == packageName || item.isOngoing) return

        val extras = item.notification.extras ?: return
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()
            ?.take(100).orEmpty()
        val body = (
            extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
                ?: extras.getCharSequence(Notification.EXTRA_TEXT)
                ?: extras.getCharSequence(Notification.EXTRA_SUB_TEXT)
            )?.toString()?.take(500).orEmpty()
        if (title.isBlank() && body.isBlank()) return

        if (worker.isShutdown) return
        try {
            worker.execute {
                CompanionTransport.postJson(
                    applicationContext,
                    "/api/mobile/notification",
                    mapOf(
                        "title" to title,
                        "text" to body,
                        "package" to item.packageName.take(160),
                    ),
                )
            }
        } catch (_: java.util.concurrent.RejectedExecutionException) {
            // The listener may be shutting down while Android delivers a final callback.
        }
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }
}
