package com.arvinnotdev.vpadconnect_mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal data class CompanionCredentials(
    val host: String,
    val port: Int,
    val token: String,
    val fingerprint: String,
)

/** Stores active-session credentials encrypted with a key held by AndroidKeyStore. */
internal object CompanionCredentialStore {
    private const val KEY_ALIAS = "vpadconnect_active_session_v1"
    private const val PREFS_NAME = "vpadconnect_secure_session"
    private const val IV_KEY = "iv"
    private const val DATA_KEY = "ciphertext"
    private const val KEYSTORE_PROVIDER = "AndroidKeyStore"

    @Synchronized
    fun save(
        context: Context,
        host: String,
        port: Int,
        token: String,
        fingerprint: String,
    ) {
        require(host.isNotBlank() && host.length <= 253) { "Invalid PC host" }
        require(port in 1..65535) { "Invalid PC port" }
        require(token.isNotBlank() && token.length <= 512) { "Invalid session token" }
        val normalizedFingerprint = normalizeFingerprint(fingerprint)
        require(Regex("^[a-f0-9]{64}$").matches(normalizedFingerprint)) {
            "Invalid TLS certificate fingerprint"
        }

        val payload = JSONObject()
            .put("host", host)
            .put("port", port)
            .put("token", token)
            .put("fingerprint", normalizedFingerprint)
            .toString()
            .toByteArray(Charsets.UTF_8)

        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(payload)
        val saved = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(IV_KEY, Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString(DATA_KEY, Base64.encodeToString(encrypted, Base64.NO_WRAP))
            .commit()
        check(saved) { "Could not persist encrypted connection credentials" }
    }

    @Synchronized
    fun load(context: Context): CompanionCredentials? {
        val preferences = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val ivValue = preferences.getString(IV_KEY, null) ?: return null
        val encryptedValue = preferences.getString(DATA_KEY, null) ?: return null
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(
                Cipher.DECRYPT_MODE,
                getOrCreateKey(),
                GCMParameterSpec(128, Base64.decode(ivValue, Base64.NO_WRAP)),
            )
            val decoded = cipher.doFinal(Base64.decode(encryptedValue, Base64.NO_WRAP))
            val payload = JSONObject(decoded.toString(Charsets.UTF_8))
            val host = payload.optString("host")
            val port = payload.optInt("port", -1)
            val token = payload.optString("token")
            val fingerprint = normalizeFingerprint(payload.optString("fingerprint"))
            if (
                host.isBlank() || host.length > 253 ||
                port !in 1..65535 || token.isBlank() || token.length > 512 ||
                !Regex("^[a-f0-9]{64}$").matches(fingerprint)
            ) {
                null
            } else {
                CompanionCredentials(host, port, token, fingerprint)
            }
        } catch (_: Exception) {
            null
        }
    }

    @Synchronized
    fun clear(context: Context) {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .clear()
            .commit()
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance(KEYSTORE_PROVIDER).apply { load(null) }
        val existing = keyStore.getEntry(KEY_ALIAS, null) as? KeyStore.SecretKeyEntry
        if (existing != null) return existing.secretKey

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE_PROVIDER)
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build(),
        )
        return generator.generateKey()
    }

    private fun normalizeFingerprint(value: String): String =
        value.lowercase().replace(Regex("[:\\s-]"), "")
}
