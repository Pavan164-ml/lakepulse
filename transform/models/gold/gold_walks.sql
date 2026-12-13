-- One row per walk: the watch's recorded walks plus walks found in the 10-minute step bins
-- (consecutive bins of 10+ minutes at 80+ steps a minute). No location is used or stored.
with recorded as (
  select session_id as walk_id, local_date, start_local, end_local, duration_min as minutes, true as recorded,
         false as is_synthetic  -- the step bins below carry the real flag
  from {{ ref('silver_exercise') }}
  where exercise = 'walking' and duration_min >= 5
),
bins as (
  select start_local, steps, is_synthetic from {{ ref('silver_steps_10min') }} where steps >= 800
),
numbered as (
  select *, unix_timestamp(start_local) div 600 as t, row_number() over (order by start_local) as rn from bins
),
islands as (
  select min(start_local) as start_local, timestampadd(MINUTE, 10, max(start_local)) as end_local,
         max(is_synthetic) as is_synthetic
  from numbered group by t - rn
),
detected as (
  select substr(sha2(cast(i.start_local as string), 256), 1, 16) as walk_id, to_date(i.start_local) as local_date,
         i.start_local, i.end_local, cast((unix_timestamp(i.end_local) - unix_timestamp(i.start_local)) / 60 as double) as minutes,
         false as recorded, i.is_synthetic
  from islands i
  left anti join recorded r on i.start_local < r.end_local and i.end_local > r.start_local
),
walks as (select * from recorded union all select * from detected),
steps_in as (
  select w.walk_id, sum(s.steps) as steps, max(s.is_synthetic) as is_synthetic
  from walks w join {{ ref('silver_steps_10min') }} s on s.start_local >= w.start_local and s.start_local < w.end_local
  group by 1
),
hr_in as (
  select w.walk_id, round(avg(h.bpm), 0) as avg_hr
  from walks w join {{ ref('silver_heart_rate') }} h on h.ts_local >= w.start_local and h.ts_local < w.end_local
  group by 1
),
meals as (
  select ts_local as meal_local from {{ ref('silver_nutrition') }} where meal in ('lunch', 'dinner')
),
after_meal as (
  select distinct w.walk_id from walks w join meals m
    on w.start_local >= timestampadd(MINUTE, 10, m.meal_local) and w.start_local < timestampadd(MINUTE, 90, m.meal_local)
)
select w.walk_id, w.local_date, w.start_local, w.end_local, round(w.minutes, 0) as minutes, s.steps,
       round(s.steps / nullif(w.minutes, 0), 0) as cadence_spm, h.avg_hr, w.recorded,
       am.walk_id is not null as after_meal,
       dayofweek(w.local_date) as weekday_num, date_format(w.local_date, 'E') as weekday,
       dayofweek(w.local_date) in (1, 7) as is_weekend,
       case when hour(w.start_local) < 11 then 'morning' when hour(w.start_local) < 16 then 'afternoon'
            when hour(w.start_local) < 20 then 'evening' else 'night' end as daypart,
       hour(w.start_local) as start_hour, coalesce(s.is_synthetic, w.is_synthetic) as is_synthetic
from walks w
left join steps_in s on s.walk_id = w.walk_id
left join hr_in h on h.walk_id = w.walk_id
left join after_meal am on am.walk_id = w.walk_id
