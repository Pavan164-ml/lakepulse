package dev.pulselake.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID

data class Habit(val id: String, val name: String, val weekdaysOnly: Boolean = false,
                 val group: String = "daily", val scored: Boolean = true)

/**
 * Habit ticks and the evening check-in. Every action is queued as one NDJSON line on the phone (so it works
 * offline) and uploaded to raw/habits/ on the next sync. The habit list comes from raw/config/habits.json.
 */
class HabitStore(private val settings: Settings) {

    fun habits(): List<Habit> = runCatching {
        val arr = JSONObject(settings.habitsJson).getJSONArray("habits")
        (0 until arr.length()).map {
            val o = arr.getJSONObject(it)
            Habit(o.getString("id"), o.optString("name", o.getString("id")), o.optBoolean("weekdays_only", false),
                  o.optString("group", "daily"), o.optBoolean("scored", true))
        }
    }.getOrDefault(emptyList())

    /** Today's habits: weekday-only ones (e.g. HRX, deep work) are left out on Saturday and Sunday. */
    fun habitsToday(date: LocalDate = LocalDate.now()): List<Habit> {
        val weekend = date.dayOfWeek.value >= 6
        return habits().filter { !(weekend && it.weekdaysOnly) }
    }

    fun doneToday(date: LocalDate = LocalDate.now()): Set<String> =
        settings.raw("done_$date").split(",").filter { it.isNotBlank() }.toSet()

    /** Tick (done = true) or undo a habit for a day. */
    fun set(habitId: String, done: Boolean, date: LocalDate = LocalDate.now()) {
        val now = (doneToday(date) + habitId).let { if (done) it else it - habitId }
        settings.putRaw("done_$date", now.joinToString(","))
        queue(JSONObject().put("type", "habit").put("event_id", UUID.randomUUID().toString())
            .put("habit_id", habitId).put("local_date", date.toString()).put("value", if (done) 1 else 0)
            .put("ticked_at", stamp()).put("action", if (done) "tick" else "undo"))
    }

    fun checkin(mood: Int, energy: Int, tags: List<String>, date: LocalDate = LocalDate.now()) {
        require(mood in 1..5 && energy in 1..5) { "Mood and energy are 1 to 5" }
        queue(JSONObject().put("type", "checkin").put("event_id", UUID.randomUUID().toString())
            .put("local_date", date.toString()).put("mood", mood).put("energy", energy)
            .put("tags", JSONArray(tags.take(3))).put("at", stamp()))
    }

    private fun stamp() = OffsetDateTime.now().format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)

    private fun queue(o: JSONObject) {
        settings.pendingEvents = settings.pendingEvents + o.toString() + "\n"
    }

    /** Uploads the queue as one file. The queue is kept if the upload fails, so nothing is lost offline. */
    fun flush(uploader: Uploader): Int {
        val lines = settings.pendingEvents
        if (lines.isBlank()) return 0
        uploader.uploadHabits("${LocalDate.now()}/phone-${System.currentTimeMillis()}.ndjson", lines.toByteArray())
        settings.pendingEvents = settings.pendingEvents.removePrefix(lines)  // keep anything queued meanwhile
        return lines.count { it == '\n' }
    }

    companion object {
        /** Habit list down, queued events up. Never throws: a failure just leaves the queue for next time. */
        fun syncAll(settings: Settings) {
            if (!settings.isComplete()) return
            val uploader = Uploader(settings)
            runCatching { uploader.downloadConfig("habits.json")?.let { settings.habitsJson = it } }
            runCatching { HabitStore(settings).flush(uploader) }
        }

        /** Runs as soon as the phone is online; queued behind the network constraint when offline. */
        fun syncSoon(context: Context) {
            val req = OneTimeWorkRequestBuilder<HabitsWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build()
            WorkManager.getInstance(context).enqueueUniqueWork("pulselake-habits", ExistingWorkPolicy.APPEND_OR_REPLACE, req)
        }
    }
}

class HabitsWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        HabitStore.syncAll(Settings(applicationContext))
        return Result.success()
    }
}
