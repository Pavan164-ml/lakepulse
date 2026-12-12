-- Heart rate at minute grain: the watch's 1-minute JSON bins where they exist, otherwise the CSV
-- reading itself, plus phone-sync samples. One row per minute, best source wins.
with bins as (
  select j.source, j.ingested_at, j.is_synthetic, j.time_offset, b.*
  from (
    select *, explode(from_json(payload,
      'array<struct<start_time:bigint,end_time:bigint,heart_rate:double,heart_rate_min:double,heart_rate_max:double>>')) as b
    from ({{ json_rows('heart_rate', 'binning_data') }}) j0
  ) j
),
from_bins as (
  select source, ingested_at, is_synthetic, 0 as grain_rank,
         timestamp_millis(start_time) as ts_utc, {{ ms_local('start_time') }} as ts_local,
         heart_rate as bpm, heart_rate_min as min_bpm, heart_rate_max as max_bpm
  from bins
),
from_rows as (
  select source, ingested_at, false as is_synthetic, 1 as grain_rank,
         {{ s_time('start_time', 'ts') }},
         {{ num(rec('heart_rate')) }} as bpm, {{ num(rec('min')) }} as min_bpm, {{ num(rec('max')) }} as max_bpm
  from ({{ samsung_latest('heart_rate') }})
),
from_phone as (
  select source, ingested_at, false as is_synthetic, 2 as grain_rank,
         {{ h_time('time', 'ts') }},
         {{ num(jf('bpm')) }} as bpm, {{ num(jf('bpm')) }} as min_bpm, {{ num(jf('bpm')) }} as max_bpm
  from ({{ hc(['HeartRate']) }})
),
unioned as (
  select *, date_trunc('minute', ts_utc) as minute_utc from (
    select * from from_bins
    union all select * from from_rows
    union all select * from from_phone
  ) where ts_utc is not null and bpm between 25 and 230
),
ranked as (
  select *, row_number() over (partition by minute_utc order by grain_rank, {{ source_rank() }}, ingested_at desc) as _rn
  from unioned
)
select minute_utc as ts_utc, date_trunc('minute', ts_local) as ts_local, to_date(ts_local) as local_date,
       hour(ts_local) as hour, bpm, coalesce(min_bpm, bpm) as min_bpm, coalesce(max_bpm, bpm) as max_bpm,
       source, is_synthetic
from ranked where _rn = 1
