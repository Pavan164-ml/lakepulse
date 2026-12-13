-- One row per workout, from Samsung and the phone sync, with weather and the watch's max heart rate.
with samsung as (
  select source, ingested_at, record['datauuid'] as source_id,
         {{ s_time('start_time', 'start') }}, {{ s_time('end_time', 'end') }},
         record['exercise_type'] as code, 'samsung' as code_source, record['title'] as title,
         {{ num(rec('duration')) }} / 60000.0 as duration_min, {{ num(rec('calorie')) }} as calories,
         {{ num0(rec('mean_heart_rate')) }} as avg_hr, {{ num0(rec('max_heart_rate')) }} as max_hr,
         {{ num0(rec('min_heart_rate')) }} as min_hr, {{ num0(rec('distance')) }} as distance_m,
         {{ num0(rec('mean_speed')) }} as avg_speed_mps, {{ num0(rec('max_speed')) }} as max_speed_mps,
         {{ num0(rec('mean_cadence')) }} as avg_cadence, {{ num0(rec('vo2_max')) }} as vo2_max
  from ({{ samsung_latest('exercise') }})
),
phone as (
  select source, ingested_at, {{ jf('id') }} as source_id, {{ h_time('start', 'start') }}, {{ h_time('end', 'end') }},
         {{ jf('exerciseType') }} as code, 'health_connect' as code_source, {{ jf('title') }} as title,
         cast(null as double) as duration_min, {{ num(jf('calories')) }} as calories,
         cast(null as double) as avg_hr, cast(null as double) as max_hr, cast(null as double) as min_hr,
         {{ num(jf('distanceM')) }} as distance_m, cast(null as double) as avg_speed_mps,
         cast(null as double) as max_speed_mps, cast(null as double) as avg_cadence, cast(null as double) as vo2_max
  from ({{ hc(['ExerciseSession']) }})
),
k as (
  select *, date_trunc('minute', start_utc) as k from (select * from samsung union all select * from phone)
  where start_utc is not null
),
best as ({{ dedupe('k', 'k') }}),
weather as (
  select record['exercise_id'] as exercise_id, {{ num(rec('temperature')) }} as temperature_c,
         {{ num(rec('humidity')) }} as humidity_pct, {{ num(rec('uv_index')) }} as uv_index,
         {{ num(rec('wind_speed')) }} as wind_speed, record['phrase'] as weather
  from ({{ samsung_latest('exercise_weather') }})
),
sensing as (
  select parent_datauuid as source_id,
         nullif(get_json_object(payload, '$.heart_rate.max_hr_custom'), '0') as max_hr_custom,
         get_json_object(payload, '$.heart_rate.max_hr_auto') as max_hr_auto
  from ({{ json_rows('exercise', 'sensing_status') }}) j
)
select substr(sha2(cast(b.start_utc as string), 256), 1, 16) as session_id, b.source_id,
       b.start_utc, b.end_utc, b.start_local, b.end_local, to_date(b.start_local) as local_date,
       coalesce(t.exercise,
                case when b.code_source = 'samsung' and try_cast(b.code as int) between 10000 and 10999 then 'strength'
                     when b.code_source = 'samsung' and try_cast(b.code as int) between 8000 and 8999 then 'dance_fitness'
                     else concat('other_', coalesce(b.code, 'unknown')) end) as exercise,
       coalesce(t.family, 'other') as family, b.title,
       b.code as exercise_code, b.code_source,  -- raw type code, matched by goals.class_goals
       coalesce(b.duration_min, {{ minutes_between('b.start_utc', 'b.end_utc') }}) as duration_min,
       b.calories, b.avg_hr, b.max_hr, b.min_hr, b.distance_m, b.avg_speed_mps, b.max_speed_mps,
       b.avg_cadence, b.vo2_max,
       try_cast(coalesce(s.max_hr_custom, s.max_hr_auto) as double) as watch_max_hr,
       w.temperature_c, w.humidity_pct, w.uv_index, w.wind_speed, w.weather, b.source
from best b
left join {{ ref('exercise_types') }} t on t.source = b.code_source and cast(t.code as string) = b.code
left join weather w on w.exercise_id = b.source_id
left join sensing s on s.source_id = b.source_id
where b._rn = 1
