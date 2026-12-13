package dev.pulselake.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.TimeUnit

/**
 * Reads what changed in Health Connect since the last sync (with a 2-day overlap; the pipeline
 * removes duplicates) and uploads it as one NDJSON file into the raw volume.
 */
class SyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val settings = Settings(applicationContext)
        if (!settings.isComplete()) {
            settings.lastStatus = "Set the workspace address, token and volume first"
            return Result.failure()
        }
        if (!HealthReader.available(applicationContext)) {
            HabitStore.syncAll(settings)
            settings.lastStatus = "Health Connect isn't available on this phone"
            return Result.failure()
        }
        HabitStore.syncAll(settings)  // habit list down, queued ticks and check-ins up; independent of Health Connect
        val reader = HealthReader(applicationContext)
        if (reader.missingPermissions().isNotEmpty()) {
            settings.lastStatus = "Health Connect permissions missing: open the app and grant them"
            return Result.failure()
        }
        val now = Instant.now()
        val from = if (settings.lastSyncMillis == 0L) now.minus(Duration.ofDays(FIRST_SYNC_DAYS))
                   else Instant.ofEpochMilli(settings.lastSyncMillis).minus(Duration.ofDays(2))
        return try {
            val lines = reader.readLines(from, now)
            if (lines.isNotEmpty()) {
                val stamp = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss").withZone(ZoneId.systemDefault()).format(now)
                val day = DateTimeFormatter.ISO_LOCAL_DATE.withZone(ZoneId.systemDefault()).format(now)
                Uploader(settings).upload("$day/hc_$stamp.ndjson", (lines.joinToString("\n") + "\n").toByteArray())
            }
            settings.lastSyncMillis = now.toEpochMilli()
            val shown = DateTimeFormatter.ofPattern("dd MMM HH:mm").withZone(ZoneId.systemDefault()).format(now)
            settings.lastStatus = "Synced ${lines.size} records at $shown"
            Result.success()
        } catch (e: SecurityException) {
            // Reading in the background needs the background-read permission (Android 14+).
            settings.lastStatus = "Health Connect blocked a background read; open the app to sync"
            Result.retry()
        } catch (e: Exception) {
            settings.lastStatus = e.message ?: "Sync failed"
            Result.retry()
        }
    }

    companion object {
        private const val FIRST_SYNC_DAYS = 30L
        private const val PERIODIC = "pulselake-sync"

        /** Twice a day, on any network, before the 06:30 and 21:30 pipeline runs. */
        fun schedule(context: Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(12, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.UPDATE, req)
        }

        fun syncNow(context: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("pulselake-sync-now", ExistingWorkPolicy.REPLACE, req)
        }
    }
}
