-- One row per hour you have data for, with the context around it. Stress triggers, sitting habits
-- and "replay my day" are read from here. Never minute rows (spec: tools return aggregates).
with steps as (
  select local_date, hour, sum(steps) as steps from {{ ref('silver_steps') }} group by 1, 2
  union all
  select s.local_date, s.hour, sum(s.steps) from {{ ref('silver_steps_10min') }} s
  left anti join (select distinct local_date from {{ ref('silver_steps') }}) d on d.local_date = s.local_date
  group by 1, 2
),
moved as (
  select local_date, hour, max(cast(moved as int)) as moved_flag, max(is_synthetic) as syn
  from {{ ref('silver_activity_hourly') }} group by 1, 2
),
hr as (
  select local_date, hour, round(avg(bpm), 1) as avg_hr, max(max_bpm) as max_hr, max(is_synthetic) as syn
  from {{ ref('silver_heart_rate') }} group by 1, 2
),
stress_m as (
  select local_date, hour, round(avg(score), 1) as avg_stress, max(score) as max_stress,
         sum(case when score >= {{ var('high_stress_score') }} then 1 else 0 end) as high_stress_min, max(is_synthetic) as syn
  from {{ ref('silver_stress_minute') }} group by 1, 2
),
stress_h as (select local_date, hour, avg(score) as avg_stress, max(coalesce(max_score, score)) as max_stress from {{ ref('silver_stress') }} group by 1, 2),
hours as (
  select local_date, hour from steps union select local_date, hour from hr union select local_date, hour from stress_h
  union select local_date, hour from stress_m
),
base as (
  select h.local_date, h.hour, timestampadd(HOUR, h.hour, cast(h.local_date as timestamp)) as hour_start,
         s.steps, m.moved_flag, hr.avg_hr, hr.max_hr,
         coalesce(sm.avg_stress, round(sh.avg_stress, 1)) as avg_stress, coalesce(sm.max_stress, sh.max_stress) as max_stress,
         sm.high_stress_min,
         coalesce(hr.syn, false) or coalesce(sm.syn, false) or coalesce(m.syn, false) as is_synthetic
  from hours h
  left join steps s on s.local_date = h.local_date and s.hour = h.hour
  left join moved m on m.local_date = h.local_date and m.hour = h.hour
  left join hr on hr.local_date = h.local_date and hr.hour = h.hour
  left join stress_m sm on sm.local_date = h.local_date and sm.hour = h.hour
  left join stress_h sh on sh.local_date = h.local_date and sh.hour = h.hour
),
ctx_sleep as (
  select distinct b.local_date, b.hour from base b join {{ ref('silver_sleep_sessions') }} s
    on b.hour_start < s.end_local and timestampadd(MINUTE, 60, b.hour_start) > s.start_local
    and least(s.end_local, timestampadd(MINUTE, 60, b.hour_start)) > timestampadd(MINUTE, 30, greatest(s.start_local, b.hour_start))
),
ctx_workout as (
  select b.local_date, b.hour,
         sum(({{ minutes_between('greatest(e.start_local, b.hour_start)', 'least(e.end_local, timestampadd(MINUTE, 60, b.hour_start))') }})) as workout_min
  from base b join {{ ref('silver_exercise') }} e
    on b.hour_start < e.end_local and timestampadd(MINUTE, 60, b.hour_start) > e.start_local
  group by 1, 2
),
ctx_breath as (
  -- a breathing session in the previous hour
  select distinct b.local_date, b.hour from base b join {{ ref('silver_breathing') }} r
    on r.start_local >= timestampadd(MINUTE, -60, b.hour_start) and r.start_local < b.hour_start
),
ctx_meal as (
  select b.local_date, b.hour, max(w.walked) as walked_after_meal, max(1) as meal_prev_hours
  from base b join {{ ref('gold_meal_walks') }} w
    on w.meal_local >= timestampadd(MINUTE, -120, b.hour_start) and w.meal_local < b.hour_start
  group by 1, 2
),
ctx_sit as (
  select b.local_date, b.hour,
         sum({{ minutes_between('greatest(k.start_local, b.hour_start)', 'least(k.end_local, timestampadd(MINUTE, 60, b.hour_start))') }}) as sedentary_min
  from base b join {{ ref('gold_sedentary_blocks') }} k
    on b.hour_start < k.end_local and timestampadd(MINUTE, 60, b.hour_start) > k.start_local
  group by 1, 2
),
prev_night as (select local_date, sleep_hours from {{ ref('gold_daily_health') }})
select b.local_date, b.hour, b.hour_start, date_format(b.local_date, 'EEE') as weekday,
       dayofweek(b.local_date) in (1, 7) as is_weekend,
       coalesce(b.steps, 0) as steps, b.moved_flag = 1 as moved,
       coalesce(b.steps, 0) >= {{ var('active_hour_min_steps') }} as active_hour,
       b.avg_hr, b.max_hr, b.avg_stress, b.max_stress, b.high_stress_min,
       sl.hour is not null as asleep,
       coalesce(w.workout_min, 0) as workout_min, coalesce(w.workout_min, 0) > 0 as in_workout,
       br.hour is not null as breathing_prev_hour,
       coalesce(m.meal_prev_hours, 0) = 1 as meal_prev_2h,
       coalesce(m.walked_after_meal, false) as walked_after_meal,
       round(coalesce(k.sedentary_min, 0)) as sedentary_min,
       pn.sleep_hours < {{ var('sleep_hours_goal') }} as short_sleep_last_night,
       b.is_synthetic
from base b
left join ctx_sleep sl on sl.local_date = b.local_date and sl.hour = b.hour
left join ctx_workout w on w.local_date = b.local_date and w.hour = b.hour
left join ctx_breath br on br.local_date = b.local_date and br.hour = b.hour
left join ctx_meal m on m.local_date = b.local_date and m.hour = b.hour
left join ctx_sit k on k.local_date = b.local_date and k.hour = b.hour
left join prev_night pn on pn.local_date = b.local_date
