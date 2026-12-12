-- Step counts in short intervals (Samsung: per-device minute rows; phone sync: Health Connect).
-- A phone and a watch both count the same walk, so each day comes from one source, and per minute
-- the larger count is kept instead of adding them up.
with samsung as (
  select source, ingested_at, {{ s_time('start_time', 'start') }},
         {{ local_ts(parse_ts(rec('end_time')), rec('time_offset')) }} as end_local,
         {{ num("coalesce(record['count'], record['step_count'])") }} as steps
  from ({{ samsung_latest('steps') }})
),
phone as (
  select source, ingested_at, {{ h_time('start', 'start') }}, {{ local_ts(parse_ts(jf('end')), jf('zoneOffset')) }} as end_local,
         {{ num(jf('count')) }} as steps
  from ({{ hc(['Steps']) }})
),
rows as (
  select *, to_date(start_local) as local_date from (select * from samsung union all select * from phone)
  where start_utc is not null and steps >= 0
),
best_source as (
  select local_date, source from (
    select local_date, source, row_number() over (partition by local_date order by {{ source_rank() }}, count(*) desc) as rk
    from rows group by local_date, source
  ) where rk = 1
),
one_source as (select r.* from rows r join best_source b using (local_date, source)),
per_minute as (
  select *, row_number() over (partition by date_trunc('minute', start_utc) order by steps desc, ingested_at desc) as _rn
  from one_source
)
select start_utc, start_local, end_local, local_date, hour(start_local) as hour, steps, source
from per_minute where _rn = 1
