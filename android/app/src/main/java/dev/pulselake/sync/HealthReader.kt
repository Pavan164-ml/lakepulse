package dev.pulselake.sync

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeightRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneOffset
import kotlin.reflect.KClass

/**
 * Reads Health Connect and flattens every record into one JSON line, in the format
 * src/pulselake/ingest/health_connect.py expects. No location, notes or photos are read.
 */
class HealthReader(context: Context) {
    val client: HealthConnectClient = HealthConnectClient.getOrCreate(context)

    companion object {
        val TYPES: List<KClass<out Record>> = listOf(
            StepsRecord::class, HeartRateRecord::class, RestingHeartRateRecord::class, SleepSessionRecord::class,
            OxygenSaturationRecord::class, ExerciseSessionRecord::class, WeightRecord::class, HeightRecord::class,
            TotalCaloriesBurnedRecord::class,
        )
        const val BACKGROUND_READ = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
        val PERMISSIONS: Set<String> = TYPES.map { HealthPermission.getReadPermission(it) }.toSet()

        fun available(context: Context): Boolean =
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE
    }

    suspend fun missingPermissions(): Set<String> =
        PERMISSIONS - client.permissionController.getGrantedPermissions()

    /** All records that changed between [from] and [to], as NDJSON lines. */
    suspend fun readLines(from: Instant, to: Instant): List<String> {
        val lines = mutableListOf<String>()
        for (type in TYPES) {
            var page: String? = null
            @Suppress("UNCHECKED_CAST")
            val recordType = type as KClass<Record>
            do {
                val resp = client.readRecords(
                    ReadRecordsRequest(recordType, TimeRangeFilter.between(from, to), pageSize = 1000, pageToken = page)
                )
                resp.records.forEach { lines += flatten(it) }
                page = resp.pageToken
            } while (!page.isNullOrEmpty())
        }
        return lines
    }

    private fun base(type: String, r: Record, offset: ZoneOffset?): JSONObject = JSONObject().apply {
        put("type", type)
        put("id", r.metadata.id)
        put("origin", r.metadata.dataOrigin.packageName)
        offset?.let { put("zoneOffset", it.id.replace("Z", "+00:00")) }
    }

    private fun interval(o: JSONObject, start: Instant, end: Instant) = o.apply {
        put("start", start.toString()); put("end", end.toString())
    }

    private fun flatten(r: Record): List<String> = when (r) {
        is StepsRecord -> listOf(interval(base("Steps", r, r.startZoneOffset), r.startTime, r.endTime)
            .put("count", r.count).toString())
        is HeartRateRecord -> r.samples.mapIndexed { i, s ->
            base("HeartRate", r, r.startZoneOffset).put("id", "${r.metadata.id}#$i")
                .put("time", s.time.toString()).put("bpm", s.beatsPerMinute).toString()
        }
        is RestingHeartRateRecord -> listOf(base("RestingHeartRate", r, r.zoneOffset)
            .put("time", r.time.toString()).put("bpm", r.beatsPerMinute).toString())
        is SleepSessionRecord -> {
            val session = interval(base("SleepSession", r, r.startZoneOffset), r.startTime, r.endTime)
            listOf(session.toString()) + r.stages.mapIndexed { i, st ->
                interval(base("SleepStage", r, r.startZoneOffset), st.startTime, st.endTime)
                    .put("id", "${r.metadata.id}#$i").put("sessionId", r.metadata.id).put("stage", st.stage).toString()
            }
        }
        is OxygenSaturationRecord -> listOf(base("OxygenSaturation", r, r.zoneOffset)
            .put("time", r.time.toString()).put("percentage", r.percentage.value).toString())
        is ExerciseSessionRecord -> listOf(interval(base("ExerciseSession", r, r.startZoneOffset), r.startTime, r.endTime)
            .put("exerciseType", r.exerciseType).apply { r.title?.let { put("title", it) } }.toString())
        is WeightRecord -> listOf(base("Weight", r, r.zoneOffset)
            .put("time", r.time.toString()).put("kg", r.weight.inKilograms).toString())
        is HeightRecord -> listOf(base("Height", r, r.zoneOffset)
            .put("time", r.time.toString()).put("meters", r.height.inMeters).toString())
        is TotalCaloriesBurnedRecord -> listOf(interval(base("TotalCalories", r, r.startZoneOffset), r.startTime, r.endTime)
            .put("kcal", r.energy.inKilocalories).toString())
        else -> emptyList()
    }
}
