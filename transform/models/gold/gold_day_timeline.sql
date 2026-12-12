-- Events for "replay my day": sleep, workouts, meals, breathing, mood check-ins, heart-rate alerts,
-- long sitting blocks and high-stress spells, one row each with a start, an end and a short label.
-- Labels are built from numbers and codes only; no free text you wrote goes in.
with stress_spells as (
  select local_date, hour_start as start_local, timestampadd(HOUR, 1, hour_start) as end_local,
         concat('High stress hour (avg ', cast(avg_stress as int), ')') as label, avg_stress as value, is_synthetic
  from {{ ref('gold_hourly_summary') }} where avg_stress >= {{ var('high_stress_score') }} and not asleep
)
select sleep_date as local_date, start_local, end_local, case when is_nap then 'nap' else 'sleep' end as kind,
       concat(case when is_nap then 'Nap ' else 'Sleep ' end, cast(round(duration_min / 60.0, 1) as string), ' h') as label,
       duration_min as value, false as is_synthetic
from {{ ref('silver_sleep_sessions') }}
union all
select local_date, start_local, end_local, 'workout',
       concat(initcap(exercise), ' ', cast(round(duration_min) as int), ' min',
              case when hard_min > 0 then concat(', ', cast(hard_min as int), ' min hard') else '' end),
       duration_min, is_synthetic
from {{ ref('gold_workout_summary') }}
union all
select local_date, meal_local, timestampadd(MINUTE, 30, meal_local), 'meal',
       concat(initcap(meal), case when walked then ', walked after' else '' end), kcal, is_synthetic
from {{ ref('gold_meal_walks') }}
union all
select local_date, start_local, timestampadd(MINUTE, cast(duration_min as int), start_local), 'breathing',
       concat('Breathing ', cast(round(duration_min) as int), ' min'), duration_min, false
from {{ ref('silver_breathing') }}
union all
select local_date, ts_local, ts_local, 'mood', concat('Mood ', cast(cast(mood as int) as string), ' of 5'), mood, false
from {{ ref('silver_mood') }}
union all
select local_date, start_local, end_local, 'hr_alert',
       concat(case when direction = 'low' then 'Low' else 'High' end, ' heart-rate alert (', cast(cast(bpm as int) as string), ' bpm)'),
       bpm, false
from {{ ref('silver_hr_alert') }}
union all
select local_date, start_local, end_local, 'sitting', concat('Sat ', cast(minutes as int), ' min'), minutes, is_synthetic
from {{ ref('gold_sedentary_blocks') }} where is_long
union all
select local_date, start_local, end_local, 'stress', label, value, is_synthetic from stress_spells
