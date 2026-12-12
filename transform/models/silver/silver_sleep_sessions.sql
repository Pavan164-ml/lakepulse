-- One row per sleep session (night sleep or nap), dated by the day you wake up.
with samsung as (
  select source, ingested_at, coalesce(record['datauuid'], record['start_time']) as source_id,
         {{ s_time('start_time', 'start') }}, {{ s_time('end_time', 'end') }},
         {{ num0(rec('efficiency')) }} as efficiency,
         {{ num0("coalesce(record['sleep_score'], record['quality'])") }} as score,
         {{ num0(rec('sleep_cycle')) }} as sleep_cycles,
         {{ num0(rec('mental_recovery')) }} as mental_recovery,
         {{ num0(rec('physical_recovery')) }} as physical_recovery,
         {{ num(rec('movement_awakening')) }} as movement_awakening,
         {{ num0(rec('deep_score')) }} as deep_score, {{ num0(rec('rem_score')) }} as rem_score,
         {{ num0(rec('latency_score')) }} as latency_score, {{ num0(rec('wake_score')) }} as wake_score,
         {{ num0(rec('total_sleep_time_score')) }} as duration_score,
         {{ num0(rec('sleep_latency')) }} / 60000.0 as latency_min,
         {{ num(rec('goal_bed_time')) }} / 60000.0 as goal_bed_min_of_day,
         {{ num(rec('goal_wake_up_time')) }} / 60000.0 as goal_wake_min_of_day
  from ({{ samsung_latest('sleep') }})
),
phone as (
  select source, ingested_at, {{ jf('id') }} as source_id,
         {{ h_time('start', 'start') }}, {{ h_time('end', 'end') }},
         cast(null as double) as efficiency, cast(null as double) as score, cast(null as double) as sleep_cycles,
         cast(null as double) as mental_recovery, cast(null as double) as physical_recovery,
         cast(null as double) as movement_awakening, cast(null as double) as deep_score,
         cast(null as double) as rem_score, cast(null as double) as latency_score, cast(null as double) as wake_score,
         cast(null as double) as duration_score, cast(null as double) as latency_min,
         cast(null as double) as goal_bed_min_of_day, cast(null as double) as goal_wake_min_of_day
  from ({{ hc(['SleepSession']) }})
),
unioned as (
  select *, date_trunc('minute', start_utc) as start_key from (select * from samsung union all select * from phone)
  where start_utc is not null and end_utc > start_utc
),
best as ({{ dedupe('unioned', 'start_key') }})
select substr(sha2(concat_ws('|', cast(start_utc as string), cast(end_utc as string)), 256), 1, 16) as session_id,
       source_id, start_utc, end_utc, start_local, end_local,
       {{ minutes_between('start_utc', 'end_utc') }} as duration_min,
       to_date(end_local) as sleep_date,
       ({{ minutes_between('start_utc', 'end_utc') }} < {{ var('nap_max_minutes') }}
         and hour(start_local) between 10 and 19) as is_nap,
       efficiency, score, sleep_cycles, mental_recovery, physical_recovery, movement_awakening,
       deep_score, rem_score, latency_score, wake_score, duration_score, latency_min,
       goal_bed_min_of_day, goal_wake_min_of_day, source
from best where _rn = 1
