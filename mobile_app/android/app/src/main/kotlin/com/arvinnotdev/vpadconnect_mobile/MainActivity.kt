package com.arvinnotdev.vpadconnect_mobile

import android.Manifest
import android.content.Context
import android.content.ContentValues
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.content.ComponentName
import android.content.ContentUris
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Surface
import android.view.WindowManager
import android.webkit.MimeTypeMap
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.util.UUID
import java.util.concurrent.Executors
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
    private var transferDirectoryResult: MethodChannel.Result? = null
    private val transferDirectoryRequestCode = 7304
    private val transferIo = Executors.newSingleThreadExecutor()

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

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "com.arvinnotdev.vpadconnect/files",
        ).setMethodCallHandler { call, result ->
            try {
                when (call.method) {
                    "getTransferDestination" -> result.success(
                        connectionPreferences.getString("transfer_directory_uri", null)
                            ?: "downloads",
                    )
                    "pickTransferDestination" -> pickTransferDestination(result)
                    "saveIncomingFile" -> {
                        val sourcePath = call.argument<String>("sourcePath")
                        val name = call.argument<String>("name")
                        if (sourcePath == null || name == null) {
                            result.error("INVALID_FILE", "The incoming file data is invalid.", null)
                        } else {
                            transferIo.execute {
                                try {
                                    val location = saveIncomingFile(File(sourcePath), name)
                                    runOnUiThread { result.success(location) }
                                } catch (error: SecurityException) {
                                    runOnUiThread {
                                        result.error(
                                            "TRANSFER_DESTINATION_ACCESS_LOST",
                                            "Android no longer grants access to the selected folder. Choose it again.",
                                            null,
                                        )
                                    }
                                } catch (error: IOException) {
                                    runOnUiThread {
                                        result.error(
                                            "TRANSFER_STORAGE_ERROR",
                                            error.message ?: "Could not save the complete file. Check free space.",
                                            null,
                                        )
                                    }
                                } catch (error: Exception) {
                                    runOnUiThread { result.error("TRANSFER_ERROR", error.message, null) }
                                }
                            }
                        }
                    }
                    "listTransferFiles" -> transferIo.execute {
                        try {
                            val files = listTransferFiles()
                            runOnUiThread { result.success(files) }
                        } catch (error: SecurityException) {
                            runOnUiThread {
                                result.error(
                                    "TRANSFER_DESTINATION_ACCESS_LOST",
                                    "Android no longer grants access to the selected folder. Choose it again.",
                                    null,
                                )
                            }
                        } catch (error: Exception) {
                            runOnUiThread {
                                result.error(
                                    "TRANSFER_LIST_FAILED",
                                    error.message ?: "Android could not read the destination folder.",
                                    null,
                                )
                            }
                        }
                    }
                    "openTransferLocation" -> {
                        val uriText = call.argument<String>("uri")
                        if (uriText == null) {
                            result.error("FILE_UNAVAILABLE", "This file is no longer available.", null)
                        } else {
                            transferIo.execute {
                                val available = isTransferLocationAvailable(uriText)
                                runOnUiThread {
                                    if (!available || !openTransferLocation(uriText)) {
                                        result.error(
                                            "FILE_UNAVAILABLE",
                                            "This file is no longer available or no app can open it.",
                                            null,
                                        )
                                    } else result.success(null)
                                }
                            }
                        }
                    }
                    "isTransferLocationAvailable" -> {
                        val uriText = call.argument<String>("uri") ?: ""
                        transferIo.execute {
                            val available = isTransferLocationAvailable(uriText)
                            runOnUiThread { result.success(available) }
                        }
                    }
                    "getTransferHistory" -> result.success(
                        connectionPreferences.getString("transfer_history", "[]") ?: "[]",
                    )
                    "setTransferHistory" -> {
                        val history = call.argument<String>("history")
                        if (history == null) {
                            result.error("INVALID_HISTORY", "Transfer history is invalid.", null)
                        } else {
                            connectionPreferences.edit().putString("transfer_history", history).apply()
                            result.success(null)
                        }
                    }
                    else -> result.notImplemented()
                }
            } catch (error: SecurityException) {
                result.error(
                    "TRANSFER_DESTINATION_ACCESS_LOST",
                    "Android no longer grants access to the selected folder. Choose it again.",
                    null,
                )
            } catch (error: IOException) {
                result.error(
                    "TRANSFER_STORAGE_ERROR",
                    "Could not save the complete file. Check free space and the destination folder.",
                    null,
                )
            } catch (error: Exception) {
                result.error("TRANSFER_ERROR", error.message, null)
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

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == transferDirectoryRequestCode) {
            val pending = transferDirectoryResult
            transferDirectoryResult = null
            val uri = data?.data
            if (resultCode == RESULT_OK && uri != null) {
                try {
                    val flags = (data?.flags ?: 0) and
                        (Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                    contentResolver.takePersistableUriPermission(uri, flags)
                    connectionPreferences.edit()
                        .putString("transfer_directory_uri", uri.toString())
                        .apply()
                    pending?.success("$uri")
                } catch (error: SecurityException) {
                    pending?.error(
                        "TRANSFER_DESTINATION_ACCESS_LOST",
                        "Android did not grant persistent access to this folder.",
                        null,
                    )
                }
            } else {
                pending?.success(null)
            }
            return
        }
        super.onActivityResult(requestCode, resultCode, data)
    }

    private fun pickTransferDestination(result: MethodChannel.Result) {
        if (transferDirectoryResult != null) {
            result.error("PICKER_ACTIVE", "The folder picker is already open.", null)
            return
        }
        transferDirectoryResult = result
        try {
            val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
                addFlags(
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or
                        Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                        Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or
                        Intent.FLAG_GRANT_PREFIX_URI_PERMISSION,
                )
            }
            startActivityForResult(intent, transferDirectoryRequestCode)
        } catch (error: ActivityNotFoundException) {
            transferDirectoryResult = null
            result.error("FOLDER_PICKER_UNAVAILABLE", "Android's folder picker is unavailable.", null)
        }
    }

    private fun validateTransferName(value: String): String {
        val name = value
        if (
            name.isEmpty() || name.isBlank() || name.length > 180 || name == "." || name == ".." ||
            name.contains('/') || name.contains('\\') ||
            name.endsWith('.') || name.endsWith(' ') ||
            name.any { it.code < 32 || it.code == 127 }
        ) {
            throw IOException("The file name is invalid.")
        }
        return name
    }

    private fun availableTransferName(name: String, existing: Set<String>): String {
        if (name !in existing) return name
        val dot = name.lastIndexOf('.')
        val stem = if (dot > 0) name.substring(0, dot) else name
        val extension = if (dot > 0) name.substring(dot) else ""
        var index = 1
        while (true) {
            val candidate = "$stem ($index)$extension"
            if (candidate !in existing) return candidate
            index++
        }
    }

    private fun existingTreeNames(tree: Uri): Set<String> {
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(
            tree,
            DocumentsContract.getTreeDocumentId(tree),
        )
        val names = mutableSetOf<String>()
        contentResolver.query(
            children,
            arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME),
            null,
            null,
            null,
        )?.use { cursor ->
            val column = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
            while (cursor.moveToNext()) {
                if (column >= 0) names.add(cursor.getString(column))
            }
        }
        return names
    }

    private fun saveIncomingFile(source: File, rawName: String): String {
        if (!source.isFile) throw IOException("The temporary download is missing.")
        val name = validateTransferName(rawName)
        val treeText = connectionPreferences.getString("transfer_directory_uri", null)
        if (treeText != null) {
            val tree = Uri.parse(treeText)
            val finalName = availableTransferName(name, existingTreeNames(tree))
            val documentId = DocumentsContract.getTreeDocumentId(tree)
            val parent = DocumentsContract.buildDocumentUriUsingTree(tree, documentId)
            val temporaryName = ".vpadconnect-${UUID.randomUUID()}.part"
            val target = DocumentsContract.createDocument(
                contentResolver,
                parent,
                mimeTypeForName(name),
                temporaryName,
            ) ?: throw IOException("Android could not create the destination file.")
            try {
                contentResolver.openOutputStream(target, "w")?.use { output ->
                    FileInputStream(source).use { input -> input.copyTo(output, 1024 * 1024) }
                } ?: throw IOException("Android could not open the destination file.")
                val renamed = try {
                    DocumentsContract.renameDocument(contentResolver, target, finalName)
                } catch (_: UnsupportedOperationException) {
                    null
                } catch (_: IllegalArgumentException) {
                    null
                }
                if (renamed != null) return renamed.toString()

                // Some document providers support create/write but not rename.
                // Fall back to copying into the final name instead of rejecting
                // an otherwise valid destination after the upload has completed.
                val finalDocument = DocumentsContract.createDocument(
                    contentResolver,
                    parent,
                    mimeTypeForName(finalName),
                    finalName,
                ) ?: throw IOException("Android could not create the final destination file.")
                try {
                    contentResolver.openInputStream(target)?.use { input ->
                        contentResolver.openOutputStream(finalDocument, "w")?.use { output ->
                            input.copyTo(output, 1024 * 1024)
                        } ?: throw IOException("Android could not write the final destination file.")
                    } ?: throw IOException("Android could not read the temporary destination file.")
                    runCatching { DocumentsContract.deleteDocument(contentResolver, target) }
                    return finalDocument.toString()
                } catch (error: Exception) {
                    runCatching { DocumentsContract.deleteDocument(contentResolver, finalDocument) }
                    throw error
                }
            } catch (error: Exception) {
                runCatching { DocumentsContract.deleteDocument(contentResolver, target) }
                throw error
            }
        }

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            throw IOException("Choose a folder with Android's folder picker on this Android version.")
        }
        val relativePath = "${Environment.DIRECTORY_DOWNLOADS}/VPadConnect/"
        val names = existingDownloadNames(relativePath)
        val finalName = availableTransferName(name, names)
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, finalName)
            put(MediaStore.Downloads.MIME_TYPE, mimeTypeForName(finalName))
            put(MediaStore.Downloads.RELATIVE_PATH, relativePath)
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val target = contentResolver.insert(collection, values)
            ?: throw IOException("Android could not create a file in Downloads.")
        try {
            contentResolver.openOutputStream(target, "w")?.use { output ->
                FileInputStream(source).use { input -> input.copyTo(output, 1024 * 1024) }
            } ?: throw IOException("Android could not open the Downloads file.")
            contentResolver.update(target, ContentValues().apply {
                put(MediaStore.Downloads.IS_PENDING, 0)
            }, null, null)
            return target.toString()
        } catch (error: Exception) {
            contentResolver.delete(target, null, null)
            throw error
        }
    }

    private fun existingDownloadNames(relativePath: String): Set<String> {
        val names = mutableSetOf<String>()
        val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        contentResolver.query(
            collection,
            arrayOf(MediaStore.Downloads.DISPLAY_NAME),
            "${MediaStore.Downloads.RELATIVE_PATH} = ?",
            arrayOf(relativePath),
            null,
        )?.use { cursor ->
            val column = cursor.getColumnIndex(MediaStore.Downloads.DISPLAY_NAME)
            while (cursor.moveToNext()) {
                if (column >= 0) names.add(cursor.getString(column))
            }
        }
        return names
    }

    private fun mimeTypeForName(name: String): String {
        val extension = name.substringAfterLast('.', "").lowercase()
        return MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension)
            ?: "application/octet-stream"
    }

    private fun listTransferFiles(): List<Map<String, Any>> {
        val treeText = connectionPreferences.getString("transfer_directory_uri", null)
        val result = mutableListOf<Map<String, Any>>()
        if (treeText != null) {
            val tree = Uri.parse(treeText)
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(
                tree,
                DocumentsContract.getTreeDocumentId(tree),
            )
            contentResolver.query(
                children,
                arrayOf(
                    DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                    DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                    DocumentsContract.Document.COLUMN_SIZE,
                    DocumentsContract.Document.COLUMN_MIME_TYPE,
                ),
                null,
                null,
                null,
            )?.use { cursor ->
                val idCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
                val nameCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                val sizeCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_SIZE)
                val typeCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_MIME_TYPE)
                while (cursor.moveToNext()) {
                    if (nameCol < 0 || typeCol < 0 || idCol < 0) continue
                    val mime = cursor.getString(typeCol)
                    val documentId = cursor.getString(idCol)
                    val displayName = cursor.getString(nameCol)
                    if (displayName.startsWith(".vpadconnect-")) continue
                    result.add(mapOf(
                        "name" to displayName,
                        "size" to if (sizeCol >= 0 && !cursor.isNull(sizeCol)) cursor.getLong(sizeCol) else 0L,
                        "uri" to DocumentsContract.buildDocumentUriUsingTree(tree, documentId).toString(),
                        "isDirectory" to (mime == DocumentsContract.Document.MIME_TYPE_DIR),
                    ))
                }
            }
            return result.sortedBy { it["name"].toString().lowercase() }
        }

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return result
        val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        contentResolver.query(
            collection,
            arrayOf(MediaStore.Downloads._ID, MediaStore.Downloads.DISPLAY_NAME, MediaStore.Downloads.SIZE),
            "${MediaStore.Downloads.RELATIVE_PATH} = ?",
            arrayOf("${Environment.DIRECTORY_DOWNLOADS}/VPadConnect/"),
            "${MediaStore.Downloads.DISPLAY_NAME} COLLATE NOCASE ASC",
        )?.use { cursor ->
            val idCol = cursor.getColumnIndex(MediaStore.Downloads._ID)
            val nameCol = cursor.getColumnIndex(MediaStore.Downloads.DISPLAY_NAME)
            val sizeCol = cursor.getColumnIndex(MediaStore.Downloads.SIZE)
            while (cursor.moveToNext()) {
                if (idCol < 0 || nameCol < 0) continue
                val displayName = cursor.getString(nameCol)
                if (displayName.startsWith(".vpadconnect-")) continue
                val uri = ContentUris.withAppendedId(collection, cursor.getLong(idCol))
                result.add(mapOf(
                    "name" to displayName,
                    "size" to if (sizeCol >= 0) cursor.getLong(sizeCol) else 0L,
                    "uri" to uri.toString(),
                    "isDirectory" to false,
                ))
            }
        }
        return result
    }

    private fun isTransferLocationAvailable(uriText: String): Boolean = try {
        val uri = Uri.parse(uriText)
        contentResolver.query(uri, arrayOf("_display_name"), null, null, null)?.use { it.moveToFirst() } == true
    } catch (_: Exception) {
        false
    }

    private fun openTransferLocation(uriText: String): Boolean {
        val uri = Uri.parse(uriText)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, contentResolver.getType(uri) ?: "*/*")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        return try {
            startActivity(Intent.createChooser(intent, "Open file"))
            true
        } catch (_: ActivityNotFoundException) {
            false
        } catch (_: SecurityException) {
            false
        }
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
        if (tab !in 0..6) return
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
