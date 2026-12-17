package com.arvinnotdev.vpadconnect_mobile

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.net.URL
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager

/** Authenticated native requests use the same pinned desktop certificate as Flutter. */
internal object CompanionTransport {
    private const val TAG = "VPadCompanionTransport"

    fun postJson(context: Context, path: String, payload: Map<String, Any>): Boolean {
        val preferences = context.getSharedPreferences("vpadconnect_connection", Context.MODE_PRIVATE)
        if (!preferences.getBoolean("connection_active", false)) return false
        val credentials = CompanionCredentialStore.load(context) ?: return false
        val host = credentials.host
        val port = credentials.port
        val token = credentials.token
        val expectedFingerprint = normalize(credentials.fingerprint)
        if (host.isBlank() || token.isBlank() || expectedFingerprint.length != 64) return false
        if (!path.startsWith("/api/") || path.contains("..") || path.contains("\\")) return false

        var connection: HttpsURLConnection? = null
        return try {
            val trustManager = object : X509TrustManager {
                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

                override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                    throw CertificateException("Client certificates are not accepted")
                }

                override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                    val certificate = chain?.firstOrNull()
                        ?: throw CertificateException("The PC did not provide a certificate")
                    val actual = MessageDigest.getInstance("SHA-256")
                        .digest(certificate.encoded)
                        .joinToString("") { "%02x".format(it) }
                    if (actual != expectedFingerprint) {
                        throw CertificateException("The PC certificate fingerprint changed")
                    }
                }
            }
            val sslContext = SSLContext.getInstance("TLS")
            sslContext.init(null, arrayOf<TrustManager>(trustManager), SecureRandom())

            connection = (URL("https://$host:$port$path").openConnection() as HttpsURLConnection).apply {
                connectTimeout = 5000
                readTimeout = 5000
                requestMethod = "POST"
                doOutput = true
                useCaches = false
                setRequestProperty("Authorization", "Bearer $token")
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
                sslSocketFactory = sslContext.socketFactory
                hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
            }
            val body = JSONObject(payload).toString().toByteArray(Charsets.UTF_8)
            connection.setFixedLengthStreamingMode(body.size)
            connection.outputStream.use { it.write(body) }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            stream?.use { input -> input.readBytes() }
            if (status !in 200..299) {
                Log.w(TAG, "PC rejected authenticated request for $path (HTTP $status)")
            }
            status in 200..299
        } catch (error: Exception) {
            Log.w(TAG, "Authenticated companion request failed for $path", error)
            false
        } finally {
            connection?.disconnect()
        }
    }

    private fun normalize(value: String): String =
        value.lowercase().replace(":", "").replace("-", "").replace(" ", "")
}
