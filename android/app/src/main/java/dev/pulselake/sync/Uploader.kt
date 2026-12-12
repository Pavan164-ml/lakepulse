package dev.pulselake.sync

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

/** Uploads one file to a Unity Catalog volume with the Databricks Files API (PUT /api/2.0/fs/files). */
class Uploader(private val settings: Settings) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS).readTimeout(120, TimeUnit.SECONDS).writeTimeout(120, TimeUnit.SECONDS)
        .build()

    fun upload(relativePath: String, body: ByteArray) {
        require(Settings.validHost(settings.host)) { "The workspace address must be https://<something>.databricks.com" }
        val path = "${settings.volumePath}/$relativePath"
        val encoded = path.split("/").joinToString("/") { URLEncoder.encode(it, "UTF-8").replace("+", "%20") }
        val req = Request.Builder()
            .url("${settings.host}/api/2.0/fs/files$encoded?overwrite=true")
            .header("Authorization", "Bearer ${settings.token}")
            .put(body.toRequestBody("application/octet-stream".toMediaType()))
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                // Never include the token or the request headers in an error message.
                val hint = when (resp.code) {
                    401, 403 -> "the token was refused or lacks WRITE VOLUME on the volume"
                    404 -> "the volume path doesn't exist"
                    else -> "HTTP ${resp.code}"
                }
                throw IllegalStateException("Upload failed: $hint")
            }
        }
    }
}
