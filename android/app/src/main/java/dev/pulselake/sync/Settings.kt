package dev.pulselake.sync

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import java.net.URI

/**
 * Where to upload and with which token. Stored with EncryptedSharedPreferences (Android Keystore),
 * so the token lives only on this phone. It is never in the APK, the repository, or a log line.
 */
class Settings(context: Context) {
    private val prefs: SharedPreferences = EncryptedSharedPreferences.create(
        context,
        "pulselake_settings",
        MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    var host: String
        get() = prefs.getString("host", "") ?: ""
        set(v) = prefs.edit().putString("host", v.trim().trimEnd('/')).apply()

    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(v) = prefs.edit().putString("token", v.trim()).apply()

    var volumePath: String
        get() = prefs.getString("volume", DEFAULT_VOLUME) ?: DEFAULT_VOLUME
        set(v) = prefs.edit().putString("volume", v.trim().trimEnd('/')).apply()

    /** Epoch millis of the last successful upload; the next sync reads from a little before it. */
    var lastSyncMillis: Long
        get() = prefs.getLong("last_sync", 0L)
        set(v) = prefs.edit().putLong("last_sync", v).apply()

    var lastStatus: String
        get() = prefs.getString("last_status", "Not synced yet") ?: ""
        set(v) = prefs.edit().putString("last_status", v).apply()

    /** Habit ticks and check-ins not uploaded yet, one JSON object per line (kept until an upload succeeds). */
    var pendingEvents: String
        get() = prefs.getString("pending_events", "") ?: ""
        set(v) = prefs.edit().putString("pending_events", v).apply()

    /** The habit list downloaded from raw/config/habits.json on each sync. */
    var habitsJson: String
        get() = prefs.getString("habits_json", "") ?: ""
        set(v) = prefs.edit().putString("habits_json", v).apply()

    fun raw(key: String): String = prefs.getString(key, "") ?: ""
    fun putRaw(key: String, value: String) = prefs.edit().putString(key, value).apply()

    fun isComplete(): Boolean = validHost(host) && token.isNotBlank() && volumePath.startsWith("/Volumes/")

    companion object {
        const val DEFAULT_VOLUME = "/Volumes/personal_os/health/raw/health_connect"

        /**
         * Only send the token to a Databricks workspace address over HTTPS. This stops a typo or a
         * pasted look-alike link from sending the token anywhere else.
         */
        fun validHost(host: String): Boolean {
            val uri = runCatching { URI(host) }.getOrNull() ?: return false
            val h = uri.host?.lowercase() ?: return false
            if (uri.scheme != "https" || uri.userInfo != null || (uri.path ?: "").trim('/').isNotEmpty()) return false
            return h.endsWith(".cloud.databricks.com") || h.endsWith(".gcp.databricks.com") ||
                h.endsWith(".azuredatabricks.net") || h.endsWith(".databricks.com")
        }
    }
}
