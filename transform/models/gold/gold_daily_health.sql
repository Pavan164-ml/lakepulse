-- One row per day with every metric, goal check and the parts that came from synthetic test data.
-- Sleep, SpO2 and overnight heart rate belong to the day you wake up.
{% set waking_hours = var('waking_end_hour') - var('waking_start_hour') %}
with
binned as (select local_date, sum(steps) as binned_steps from {{ ref('silver_steps') }} group by 1),
hourly_steps as (
  select local_date, hour, sum(steps) as steps, false as is_synthetic from {{ ref('silver_steps') }} group by 1, 2
  union all
  select s.local_date, s.hour, sum(s.steps), max(s.is_synthetic) from {{ ref('silver_steps_10min') }} s
  left anti join (select distinct local_date from {{ ref('silver_steps') }}) d on d.local_date = s.local_date
  group by 1, 2
),
waking as (
  select local_date,
         sum(case when steps >= {{ var('active_hour_min_steps') }} then 1 else 0 end) as active_hours,
         max(is_synthetic) as bins_synthetic
  from hourly_steps
  where hour between {{ var('waking_start_hour') }} and {{ var('waking_end_hour') - 1 }}
  group by 1
),
sitting as (
  select local_date, max(minutes) as longest_sitting_min,
         sum(case when is_long then 1 else 0 end) as long_sitting_spells,
         sum(case when is_long then minutes else 0 end) as long_sitting_min,
         sum(minutes) as sedentary_min, max(is_synthetic) as sitting_synthetic
  from {{ ref('gold_sedentary_blocks') }} group by 1
),
stage_min as (
  select session_id,
         sum(case when stage = 'awake' then minutes end) as awake, sum(case when stage = 'light' then minutes end) as light,
         sum(case when stage = 'deep' then minutes end) as deep, sum(case when stage = 'rem' then minutes end) as rem
  from {{ ref('silver_sleep_stages') }} group by 1
),
sleep as (
  select s.sleep_date as local_date, sum(s.duration_min) as time_in_bed_min,
         sum(m.awake) as awake_min, sum(m.light) as light_min, sum(m.deep) as deep_min, sum(m.rem) as rem_min,
         min(s.start_local) as bedtime, max(s.end_local) as wake_time,
         avg(s.efficiency) as sleep_efficiency, avg(s.score) as sleep_score,
         avg(s.mental_recovery) as mental_recovery, avg(s.physical_recovery) as physical_recovery,
         sum(s.sleep_cycles) as sleep_cycles, count(*) as sleep_sessions
  from {{ ref('silver_sleep_sessions') }} s left join stage_min m on m.session_id = s.session_id
  where not s.is_nap group by 1
),
naps as (select sleep_date as local_date, sum(duration_min) as nap_min from {{ ref('silver_sleep_sessions') }} where is_nap group by 1),
heart as (
  select local_date, round(avg(bpm), 1) as avg_hr, max(max_bpm) as max_hr,
         cast(percentile_approx(min_bpm, 0.05) as double) as daytime_low_hr, count(*) as hr_minutes,
         max(is_synthetic) as hr_synthetic
  from {{ ref('silver_heart_rate') }} group by 1
),
stress_minute as (
  select local_date, avg(score) as avg_stress_min, max(score) as max_stress_min,
         sum(case when score >= {{ var('high_stress_score') }} then 1 else 0 end) as high_stress_minutes,
         max(is_synthetic) as stress_synthetic
  from {{ ref('silver_stress_minute') }} group by 1
),
stress_hourly as (
  select local_date, avg(score) as avg_stress_hr, max(coalesce(max_score, score)) as max_stress_hr,
         sum(case when score >= {{ var('high_stress_score') }} then 1 else 0 end) as high_stress_readings
  from {{ ref('silver_stress') }} group by 1
),
ox as (
  select local_date, round(avg(spo2), 1) as avg_spo2, min(min_spo2) as min_spo2, sum(low_duration_min) as low_spo2_min
  from {{ ref('silver_spo2') }} group by 1
),
wk as (
  -- walks are their own category, not workouts
  select local_date, count(*) as workouts, round(sum(duration_min), 1) as workout_min,
         round(sum(calories), 1) as workout_calories, array_join(array_sort(collect_set(exercise)), ', ') as workout_types
  from {{ ref('silver_exercise') }} where exercise <> 'walking' group by 1
),
walks as (
  select local_date, count(*) as walks, round(sum(duration_min), 1) as walk_min
  from {{ ref('silver_exercise') }} where exercise = 'walking' group by 1
),
body_day as (
  select local_date, max_by(weight_kg, ts_utc) as weight_logged_kg, max_by(bmi, ts_utc) as bmi_logged,
         max_by(body_fat_pct, ts_utc) as body_fat_pct, max_by(skeletal_muscle_kg, ts_utc) as skeletal_muscle_kg
  from {{ ref('silver_body') }} group by 1
),
food as (
  select local_date, round(sum(kcal)) as calories_in, round(sum(protein_g), 1) as protein_g,
         round(sum(caffeine_mg)) as caffeine_mg, count(*) as meals_logged
  from {{ ref('silver_nutrition') }} group by 1
),
water as (select local_date, sum(ml) as water_ml from {{ ref('silver_water') }} group by 1),
mood as (select local_date, round(avg(mood), 1) as mood, count(*) as mood_checkins from {{ ref('silver_mood') }} group by 1),
alerts as (
  select local_date, count(*) as hr_alerts, sum(case when direction = 'low' then 1 else 0 end) as low_hr_alerts
  from {{ ref('silver_hr_alert') }} group by 1
),
breath as (select local_date, count(*) as breathing_sessions, sum(duration_min) as breathing_min from {{ ref('silver_breathing') }} group by 1),
burn as (select local_date, max(total_burned_kcal) as calories_out, max(active_kcal) as active_kcal from {{ ref('silver_calories_daily') }} group by 1),
floors as (select local_date, max(floors) as floors from {{ ref('silver_floors_daily') }} group by 1),
act as (select * from {{ ref('silver_daily_activity') }}),
night as (select * from {{ ref('gold_overnight_hr') }}),
dates as (
  select local_date from act union select local_date from binned union select local_date from sleep
  union select local_date from heart union select local_date from stress_hourly union select local_date from ox
  union select local_date from wk union select local_date from body_day union select local_date from food
  union select local_date from mood union select local_date from naps
),
joined as (
  select d.local_date,
         act.steps as samsung_steps, binned.binned_steps, act.distance_m, act.calories as activity_calories,
         act.active_min, act.walk_steps, act.run_steps, act.gait_speed_mps, act.gait_cadence_spm,
         act.step_streak_days, act.activity_streak_days, act.activity_score, act.move_hourly_count,
         act.samsung_longest_idle_min, coalesce(act.is_synthetic, false) as streak_synthetic,
         -- real "moved this hour" counts beat hour shapes taken from generated 10-minute bins
         case when coalesce(waking.bins_synthetic, false) and act.move_hourly_count is not null
              then least(act.move_hourly_count, {{ waking_hours }}) else waking.active_hours end as active_hours,
         coalesce(waking.bins_synthetic, false) and act.move_hourly_count is null as active_synthetic,
         coalesce(sitting.sitting_synthetic, false) as sitting_synthetic,
         sitting.longest_sitting_min, sitting.long_sitting_spells, sitting.long_sitting_min,
         sitting.sedentary_min,
         sleep.time_in_bed_min, sleep.awake_min, sleep.light_min, sleep.deep_min, sleep.rem_min, sleep.bedtime,
         sleep.wake_time, sleep.sleep_efficiency, sleep.sleep_score, sleep.mental_recovery, sleep.physical_recovery,
         sleep.sleep_cycles, sleep.sleep_sessions, naps.nap_min,
         heart.avg_hr, heart.max_hr, heart.daytime_low_hr, heart.hr_minutes, coalesce(heart.hr_synthetic, false) as hr_synthetic,
         night.overnight_low_hr, night.sleeping_avg_hr, night.overnight_dip_pct,
         coalesce(night.is_synthetic, false) as night_synthetic,
         -- the watch's hourly summaries are the headline; minute bins add detail (high-stress minutes)
         round(coalesce(sh.avg_stress_hr, sm.avg_stress_min), 1) as avg_stress,
         coalesce(sh.max_stress_hr, sm.max_stress_min) as max_stress,
         sm.high_stress_minutes, sh.high_stress_readings, coalesce(sm.stress_synthetic, false) as stress_synthetic,
         ox.avg_spo2, ox.min_spo2, ox.low_spo2_min,
         wk.workouts, wk.workout_min, wk.workout_calories, wk.workout_types, walks.walks, walks.walk_min,
         body_day.weight_logged_kg, body_day.bmi_logged, body_day.body_fat_pct, body_day.skeletal_muscle_kg,
         food.calories_in, food.protein_g, food.caffeine_mg, food.meals_logged, water.water_ml,
         burn.calories_out, burn.active_kcal, floors.floors, mood.mood, mood.mood_checkins,
         alerts.hr_alerts, alerts.low_hr_alerts, breath.breathing_sessions, breath.breathing_min
  from dates d
  left join act on act.local_date = d.local_date
  left join binned on binned.local_date = d.local_date
  left join waking on waking.local_date = d.local_date
  left join sitting on sitting.local_date = d.local_date
  left join sleep on sleep.local_date = d.local_date
  left join naps on naps.local_date = d.local_date
  left join heart on heart.local_date = d.local_date
  left join night on night.local_date = d.local_date
  left join stress_minute sm on sm.local_date = d.local_date
  left join stress_hourly sh on sh.local_date = d.local_date
  left join ox on ox.local_date = d.local_date
  left join wk on wk.local_date = d.local_date
  left join walks on walks.local_date = d.local_date
  left join body_day on body_day.local_date = d.local_date
  left join food on food.local_date = d.local_date
  left join water on water.local_date = d.local_date
  left join burn on burn.local_date = d.local_date
  left join floors on floors.local_date = d.local_date
  left join mood on mood.local_date = d.local_date
  left join alerts on alerts.local_date = d.local_date
  left join breath on breath.local_date = d.local_date
  where d.local_date is not null
),
shaped as (
  select *,
    case when coalesce(samsung_steps, 0) = 0 and binned_steps is null and distance_m is null then null
         else greatest(coalesce(samsung_steps, 0), coalesce(binned_steps, 0)) end as steps,
    coalesce(active_hours, move_hourly_count) as active_hours_any,
    time_in_bed_min - coalesce(awake_min, 0) as sleep_min,
    coalesce(overnight_low_hr, daytime_low_hr) as resting_hr,
    -- last known weight, carried forward for up to 30 days after a weigh-in
    case when datediff(local_date, last(case when weight_logged_kg is not null then local_date end, true)
                       over (order by local_date rows between unbounded preceding and current row)) <= 30
         then last(weight_logged_kg, true) over (order by local_date rows between unbounded preceding and current row) end as weight_kg,
    case when datediff(local_date, last(case when bmi_logged is not null then local_date end, true)
                       over (order by local_date rows between unbounded preceding and current row)) <= 30
         then last(bmi_logged, true) over (order by local_date rows between unbounded preceding and current row) end as bmi
  from joined
)
select local_date,
       steps, distance_m, activity_calories, active_min, walk_steps, run_steps, gait_speed_mps, gait_cadence_spm,
       floors, step_streak_days, activity_streak_days, activity_score,
       active_hours_any as active_hours,
       case when active_hours_any is not null then {{ waking_hours }} - active_hours_any end as inactive_hours,
       longest_sitting_min, coalesce(long_sitting_spells, 0) as long_sitting_spells, long_sitting_min, sedentary_min,
       samsung_longest_idle_min,
       time_in_bed_min, sleep_min, round(sleep_min / 60.0, 2) as sleep_hours, awake_min, light_min, deep_min, rem_min,
       bedtime, wake_time,
       -- bedtime as minutes after midnight of the evening before: 23:30 -> 1410, 00:30 -> 1470
       case when bedtime is null then null
            when to_date(bedtime) < local_date then hour(bedtime) * 60 + minute(bedtime)
            else 1440 + hour(bedtime) * 60 + minute(bedtime) end as bedtime_min,
       sleep_efficiency, sleep_score, mental_recovery, physical_recovery, sleep_cycles, sleep_sessions, nap_min,
       -- 7-day sleep debt: hours short of the goal over the last week (nights with no data count as 0)
       round(sum(greatest({{ var('sleep_hours_goal') }} - coalesce(sleep_min / 60.0, {{ var('sleep_hours_goal') }}), 0))
             over (order by local_date rows between 6 preceding and current row), 1) as sleep_debt_7d_hours,
       avg_hr, max_hr, resting_hr, overnight_low_hr, daytime_low_hr, sleeping_avg_hr, overnight_dip_pct, hr_minutes,
       avg_stress, max_stress, high_stress_minutes, high_stress_readings,
       avg_spo2, min_spo2, low_spo2_min, coalesce(hr_alerts, 0) as hr_alerts, coalesce(low_hr_alerts, 0) as low_hr_alerts,
       coalesce(workouts, 0) as workouts, coalesce(workout_min, 0.0) as workout_min, workout_calories, workout_types,
       coalesce(walks, 0) as walks, coalesce(walk_min, 0.0) as walk_min,
       weight_logged_kg, round(weight_kg, 1) as weight_kg, bmi, body_fat_pct, skeletal_muscle_kg,
       calories_in, calories_out, active_kcal, protein_g, caffeine_mg, meals_logged, water_ml,
       mood, mood_checkins, breathing_sessions, breathing_min,
       steps >= {{ var('steps_goal') }} as steps_goal_met,
       sleep_min / 60.0 >= {{ var('sleep_hours_goal') }} as sleep_goal_met,
       longest_sitting_min <= {{ var('max_sitting_minutes') }} as sitting_ok,
       date_format(local_date, 'EEE') as weekday, dayofweek(local_date) in (1, 7) as is_weekend,
       cast(date_trunc('week', local_date) as date) as week_start,
       steps is not null as has_steps, sleep_min is not null as has_sleep, hr_minutes is not null as has_heart,
       avg_stress is not null as has_stress, avg_spo2 is not null as has_spo2,
       concat_ws(', ',
         case when hr_synthetic or night_synthetic then 'minute heart rate' end,
         case when stress_synthetic then 'minute stress' end,
         case when active_synthetic then 'active hours' end,
         case when sitting_synthetic then 'sitting' end,
         case when streak_synthetic then 'step streak' end) as synthetic_parts,
       (hr_synthetic or night_synthetic or stress_synthetic or streak_synthetic or active_synthetic or sitting_synthetic) as is_synthetic
from shaped
