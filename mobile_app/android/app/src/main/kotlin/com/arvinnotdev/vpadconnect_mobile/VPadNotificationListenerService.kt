package com.arvinnotdev.vpadconnect_mobile

import android.app.Notification
import android.content.ComponentName
import android.os.Build
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ThreadFactory
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit

/** Mirrors user-visible notification content through the native Android listener binding. */
class VPadNotificationListenerService : NotificationListenerService() {
    companion object {
        private const val TAG = "VPadNotificationMirror"
        private const val MAX_TITLE_CHARS = 100
        private const val MAX_BODY_CHARS = 500
        private const val MAX_PACKAGE_CHARS = 160
        private const val QUEUE_CAPACITY = 32

        @Volatile
        var listenerConnected: Boolean = false
            private set
    }

    // Notification callbacks must never perform network I/O on Android's listener thread.
    // A bounded queue prevents notification storms from growing memory without a limit.
    private val worker = ThreadPoolExecutor(
        1,
        1,
        0L,
        TimeUnit.MILLISECONDS,
        ArrayBlockingQueue(QUEUE_CAPACITY),
        ThreadFactory { task ->
            Thread(task, "VPadConnect-NotificationMirror").apply { isDaemon = true }
        },
        ThreadPoolExecutor.DiscardOldestPolicy(),
    )

    override fun onListenerConnected() {
        super.onListenerConnected()
        listenerConnected = true
        Log.i(TAG, "Android Notification Access listener connected")
    }

    override fun onListenerDisconnected() {
        listenerConnected = false
        super.onListenerDisconnected()
        try {
            // Android can temporarily detach notification listeners. Ask the system
            // to bind this declared service again instead of waiting for an app restart.
            NotificationListenerService.requestRebind(
                ComponentName(applicationContext, VPadNotificationListenerService::class.java),
            )
        } catch (error: SecurityException) {
            Log.w(TAG, "Notification listener rebind was denied; access may have been revoked", error)
        } catch (error: IllegalStateException) {
            Log.w(TAG, "Notification listener could not be rebound", error)
        }
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        val item = sbn ?: return
        val preferences = getSharedPreferences("vpadconnect_connection", MODE_PRIVATE)
        if (
            !listenerConnected ||
            !preferences.getBoolean("connection_active", false) ||
            !preferences.getBoolean("mirror_notifications", false)
        ) return

        val notification = item.notification ?: return
        if (
            item.packageName == packageName ||
            item.isOngoing ||
            (notification.flags and Notification.FLAG_GROUP_SUMMARY) != 0
        ) return

        val extras = notification.extras ?: return
        val title: String
        val body: String
        try {
            title = (
                extras.getCharSequence(Notification.EXTRA_TITLE)
                    ?: extras.getCharSequence("android.title.big")
                    ?: extras.getCharSequence("android.conversationTitle")
            )?.toString()?.trim()?.take(MAX_TITLE_CHARS).orEmpty()
            body = extractNotificationBody(extras)
                .trim()
                .take(MAX_BODY_CHARS)
        } catch (error: RuntimeException) {
            Log.w(TAG, "Ignoring notification with unreadable extras", error)
            return
        }

        if (title.isBlank() && body.isBlank()) return

        val safePackageName = item.packageName.take(MAX_PACKAGE_CHARS)
        val safeTitle = title.ifBlank { appLabelFor(safePackageName) }
        val safeBody = body.ifBlank { "New notification" }

        if (worker.isShutdown) return
        try {
            worker.execute {
                // The native service uses encrypted Android Keystore credentials,
                // the pinned desktop certificate, and the per-device Windows permission.
                val payload = mapOf(
                    "title" to safeTitle,
                    "text" to safeBody,
                    "package" to safePackageName,
                )
                for (attempt in 0..1) {
                    val currentPreferences = getSharedPreferences(
                        "vpadconnect_connection",
                        MODE_PRIVATE,
                    )
                    if (
                        Thread.currentThread().isInterrupted ||
                        !currentPreferences.getBoolean("connection_active", false) ||
                        !currentPreferences.getBoolean("mirror_notifications", false)
                    ) return@execute
                    if (CompanionTransport.postJson(
                            applicationContext,
                            "/api/mobile/notification",
                            payload,
                        )
                    ) return@execute
                    if (attempt == 0) {
                        try {
                            Thread.sleep(500L)
                        } catch (_: InterruptedException) {
                            Thread.currentThread().interrupt()
                            return@execute
                        }
                    }
                }
                Log.w(TAG, "Could not deliver a mirrored notification to the paired PC")
            }
        } catch (_: RejectedExecutionException) {
            // The listener may be shutting down while Android delivers a final callback.
        }
    }

    private fun extractNotificationBody(extras: Bundle): String {
        // MessagingStyle carries the actual conversation messages separately from
        // EXTRA_TEXT, which some apps populate with a generic "new messages" summary.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val messageBundles = extras.getParcelableArray(Notification.EXTRA_MESSAGES)
            if (!messageBundles.isNullOrEmpty()) {
                val latestMessage = Notification.MessagingStyle.Message
                    .getMessagesFromBundleArray(messageBundles)
                    .lastOrNull()
                    ?.text
                    ?.toString()
                if (!latestMessage.isNullOrBlank()) return latestMessage
            }
        }

        val directText = sequenceOf(
            Notification.EXTRA_BIG_TEXT,
            Notification.EXTRA_TEXT,
            Notification.EXTRA_SUB_TEXT,
        ).mapNotNull { key -> extras.getCharSequence(key)?.toString()?.takeIf(String::isNotBlank) }
            .firstOrNull()
        if (directText != null) return directText

        return extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)
            ?.joinToString(separator = "\n") { it.toString() }
            .orEmpty()
    }

    private fun appLabelFor(packageName: String): String {
        return try {
            packageManager.getApplicationLabel(
                packageManager.getApplicationInfo(packageName, 0),
            ).toString().take(MAX_TITLE_CHARS)
        } catch (_: Exception) {
            packageName
        }
    }

    override fun onDestroy() {
        listenerConnected = false
        worker.shutdownNow()
        super.onDestroy()
    }
}
