-- Workouts with quality: heart-rate zones, how fast your heart rate came down after (recovery),
-- pace, weather, and the day around it. Zones use the watch's max heart rate when it has one.
with ex as (select * from {{ ref('silver_exercise') }}),
hr_in as (
  select e.session_id, h.bpm, h.is_synthetic,
         h.bpm / coalesce(e.watch_max_hr, {{ var('max_hr') }}) as pct_max
  from ex e join {{ ref('silver_heart_rate') }} h on h.ts_utc >= e.start_utc and h.ts_utc < e.end_utc
),
zones as (
  select session_id, count(*) as hr_minutes, round(avg(bpm), 1) as avg_hr_minute, max(bpm) as peak_hr_minute,
         sum(case when pct_max < 0.6 then 1 else 0 end) as z1_min,
         sum(case when pct_max >= 0.6 and pct_max < 0.7 then 1 else 0 end) as z2_min,
         sum(case when pct_max >= 0.7 and pct_max < 0.8 then 1 else 0 end) as z3_min,
         sum(case when pct_max >= 0.8 and pct_max < 0.9 then 1 else 0 end) as z4_min,
         sum(case when pct_max >= 0.9 then 1 else 0 end) as z5_min,
         max(is_synthetic) as is_synthetic
  from hr_in group by 1
),
end_hr as (
  -- average of the last 2 minutes of the workout
  select e.session_id, avg(h.bpm) as end_hr
  from ex e join {{ ref('silver_heart_rate') }} h
    on h.ts_utc >= timestampadd(MINUTE, -2, e.end_utc) and h.ts_utc < e.end_utc
  group by 1
),
after_hr as (
  select e.session_id,
         avg(case when h.ts_utc >= timestampadd(MINUTE, 1, e.end_utc) and h.ts_utc < timestampadd(MINUTE, 2, e.end_utc) then h.bpm end) as hr_1min_after,
         avg(case when h.ts_utc >= timestampadd(MINUTE, 5, e.end_utc) and h.ts_utc < timestampadd(MINUTE, 6, e.end_utc) then h.bpm end) as hr_5min_after
  from ex e join {{ ref('silver_heart_rate') }} h
    on h.ts_utc >= timestampadd(MINUTE, 1, e.end_utc) and h.ts_utc < timestampadd(MINUTE, 6, e.end_utc)
  group by 1
),
daily as (select local_date, sleep_hours, steps, resting_hr from {{ ref('gold_daily_health') }})
select e.session_id, e.local_date, e.start_local, e.end_local, e.exercise, e.family, e.title,
       e.exercise_code, e.code_source,
       round(e.duration_min, 1) as duration_min, e.calories, coalesce(e.avg_hr, z.avg_hr_minute) as avg_hr,
       coalesce(e.max_hr, z.peak_hr_minute) as max_hr, e.min_hr, e.distance_m,
       round(e.avg_speed_mps, 2) as avg_speed_mps, e.avg_cadence, e.vo2_max,
       case when e.distance_m > 200 then round(e.duration_min / (e.distance_m / 1000.0), 2) end as pace_min_per_km,
       coalesce(e.watch_max_hr, {{ var('max_hr') }}) as max_hr_used,
       z.hr_minutes, z.z1_min, z.z2_min, z.z3_min, z.z4_min, z.z5_min,
       z.z4_min + z.z5_min as hard_min,
       round(eh.end_hr - a.hr_1min_after, 1) as hr_drop_1min,
       round(eh.end_hr - a.hr_5min_after, 1) as hr_drop_5min,
       e.temperature_c, e.humidity_pct, e.weather,
       nxt.sleep_hours as sleep_hours_after, d.steps as day_steps, d.resting_hr as day_resting_hr,
       e.source, coalesce(z.is_synthetic, false) as is_synthetic
from ex e
left join zones z on z.session_id = e.session_id
left join end_hr eh on eh.session_id = e.session_id
left join after_hr a on a.session_id = e.session_id
left join daily d on d.local_date = e.local_date
left join daily nxt on nxt.local_date = date_add(e.local_date, 1)
