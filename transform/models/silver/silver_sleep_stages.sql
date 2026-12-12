with samsung as (
  select source, ingested_at, {{ s_time('start_time', 'start') }}, {{ s_time('end_time', 'end') }},
         case record['stage'] when '40001' then 'awake' when '40002' then 'light'
                              when '40003' then 'deep' when '40004' then 'rem' else 'unknown' end as stage
  from ({{ samsung_latest('sleep_stage') }})
),
phone as (
  select source, ingested_at, {{ h_time('start', 'start') }}, {{ h_time('end', 'end') }},
         case {{ jf('stage') }} when '1' then 'awake' when '2' then 'light' when '3' then 'awake'
              when '4' then 'light' when '5' then 'deep' when '6' then 'rem' when '7' then 'awake'
              else 'unknown' end as stage
  from ({{ hc(['SleepStage']) }})
),
unioned as (
  select *, date_trunc('minute', start_utc) as k from (select * from samsung union all select * from phone)
  where start_utc is not null and end_utc > start_utc
),
best as ({{ dedupe('unioned', 'k') }})
select s.session_id, b.start_utc, b.end_utc, b.start_local, b.end_local, b.stage,
       {{ minutes_between('b.start_utc', 'b.end_utc') }} as minutes, b.source
from best b
join {{ ref('silver_sleep_sessions') }} s on b.start_utc >= s.start_utc and b.start_utc < s.end_utc
where b._rn = 1
