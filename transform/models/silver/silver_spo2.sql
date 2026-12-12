-- Blood oxygen. The Fit3 measures it during sleep, so a session belongs to the day you wake up.
with samsung as (
  select source, ingested_at, {{ s_time('start_time', 'ts') }},
         coalesce({{ local_ts(parse_ts(rec('end_time')), rec('time_offset')) }},
                  {{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as end_local,
         {{ num(rec('spo2')) }} as spo2,
         coalesce({{ num(rec('min')) }}, {{ num(rec('spo2')) }}) as min_spo2,
         {{ num(rec('max')) }} as max_spo2,
         {{ num(rec('low_duration')) }} as low_duration_min
  from ({{ samsung_latest('spo2') }})
),
phone as (
  select source, ingested_at, {{ h_time('time', 'ts') }}, {{ local_ts(parse_ts(jf('time')), jf('zoneOffset')) }} as end_local,
         {{ num(jf('percentage')) }} as spo2, {{ num(jf('percentage')) }} as min_spo2,
         {{ num(jf('percentage')) }} as max_spo2, cast(null as double) as low_duration_min
  from ({{ hc(['OxygenSaturation']) }})
),
k as (
  select *, date_trunc('minute', ts_utc) as k from (select * from samsung union all select * from phone)
  where ts_utc is not null and spo2 between 70 and 100
),
best as ({{ dedupe('k', 'k') }})
select ts_utc, ts_local, end_local, to_date(end_local) as local_date, spo2, min_spo2, max_spo2, low_duration_min, source
from best where _rn = 1
