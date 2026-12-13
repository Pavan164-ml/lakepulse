package dev.pulselake.sync

import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContract
import androidx.appcompat.app.AppCompatActivity
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.lifecycleScope
import androidx.work.WorkManager
import kotlinx.coroutines.launch

/**
 * One screen: workspace address, token, volume path, grant Health Connect access, sync now.
 * The token field never shows the saved token back; it only says whether one is saved.
 */
class MainActivity : AppCompatActivity() {
    private lateinit var settings: Settings
    private lateinit var status: TextView

    private val permissionContract: ActivityResultContract<Set<String>, Set<String>> =
        PermissionController.createRequestPermissionResultContract()
    private val permissionLauncher = registerForActivityResult(permissionContract) { granted ->
        val missing = HealthReader.PERMISSIONS - granted
        toast(if (missing.isEmpty()) "Health Connect access granted" else "Some permissions were not granted")
        refresh()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        settings = Settings(this)
        val pad = (16 * resources.displayMetrics.density).toInt()
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad) }

        fun label(t: String) = TextView(this).apply { text = t; setPadding(0, pad, 0, 0) }
        val host = EditText(this).apply {
            hint = "https://<workspace>.cloud.databricks.com"; setText(settings.host)
            inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        val token = EditText(this).apply {
            hint = if (settings.token.isBlank()) "Paste your Databricks token" else "Token saved (paste a new one to replace)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val volume = EditText(this).apply { setText(settings.volumePath) }
        status = TextView(this).apply { setPadding(0, pad, 0, 0) }

        col.addView(TextView(this).apply {
            text = "PulseLake Sync copies Health Connect data (steps, heart rate, sleep, oxygen, workouts, weight) " +
                "to your own Databricks volume twice a day. It reads only; it never writes health data, and it " +
                "doesn't read location."
        })
        col.addView(label("Workspace address")); col.addView(host)
        col.addView(label("Token (stored encrypted on this phone only)")); col.addView(token)
        col.addView(label("Volume folder")); col.addView(volume)
        col.addView(Button(this).apply {
            text = "Save"
            setOnClickListener {
                if (!Settings.validHost(host.text.toString().trim().trimEnd('/'))) {
                    toast("Use your workspace address, like https://abc-123.cloud.databricks.com"); return@setOnClickListener
                }
                settings.host = host.text.toString()
                if (token.text.isNotBlank()) settings.token = token.text.toString()
                token.text.clear()
                settings.volumePath = volume.text.toString()
                SyncWorker.schedule(this@MainActivity)
                toast("Saved. Syncs run twice a day.")
                refresh()
            }
        })
        col.addView(Button(this).apply {
            text = "Grant Health Connect access"
            setOnClickListener {
                if (!HealthReader.available(this@MainActivity)) toast("Install or update Health Connect first")
                else permissionLauncher.launch(HealthReader.PERMISSIONS + HealthReader.BACKGROUND_READ)
            }
        })
        col.addView(Button(this).apply {
            text = "Habits and check-in"
            setOnClickListener { startActivity(android.content.Intent(this@MainActivity, HabitsActivity::class.java)) }
        })
        col.addView(Button(this).apply {
            text = "Sync now"
            setOnClickListener { SyncWorker.syncNow(this@MainActivity); toast("Syncing...") }
        })
        col.addView(status)
        setContentView(ScrollView(this).apply { addView(col) })

        WorkManager.getInstance(this).getWorkInfosForUniqueWorkLiveData("pulselake-sync-now").observe(this) { refresh() }
        refresh()
    }

    override fun onResume() {
        super.onResume()
        // Opening the app is always allowed to read Health Connect, so sync then too.
        if (settings.isComplete()) SyncWorker.syncNow(this)
    }

    private fun refresh() {
        lifecycleScope.launch {
            val perms = if (HealthReader.available(this@MainActivity))
                (if (HealthReader(this@MainActivity).missingPermissions().isEmpty()) "granted" else "not granted yet")
                else "Health Connect not available"
            status.text = "Health Connect access: $perms\nSettings: ${if (settings.isComplete()) "complete" else "incomplete"}" +
                "\nLast sync: ${settings.lastStatus}"
        }
    }

    private fun toast(t: String) = Toast.makeText(this, t, Toast.LENGTH_LONG).show()
}
