-- One row per week (Monday start), with the change against your previous 4 weeks.
with w as (
  select week_start, count(*) as days_with_data,
         round(avg(steps), 0) as avg_steps, sum(steps) as total_steps,
         sum(cast(steps_goal_met as int)) as days_steps_goal,
         round(avg(sleep_hours), 2) as avg_sleep_hours, sum(cast(sleep_goal_met as int)) as days_sleep_goal,
         round(avg(deep_min), 0) as avg_deep_min, round(avg(rem_min), 0) as avg_rem_min,
         round(stddev(bedtime_min), 0) as bedtime_std_min,
         round(avg(resting_hr), 1) as avg_resting_hr, round(avg(avg_hr), 1) as avg_hr,
         round(avg(avg_stress), 1) as avg_stress, round(avg(avg_spo2), 1) as avg_spo2, min(min_spo2) as min_spo2,
         sum(workouts) as workouts, round(sum(workout_min), 0) as workout_min,
         sum(walks) as walks, round(sum(walk_min), 0) as walk_min,
         round(avg(inactive_hours), 1) as avg_inactive_hours,
         round(avg(longest_sitting_min), 0) as avg_longest_sitting_min,
         sum(long_sitting_spells) as long_sitting_spells, sum(hr_alerts) as hr_alerts,
         round(min_by(weight_kg, case when weight_logged_kg is not null then local_date end), 1) as weight_start,
         round(max_by(weight_kg, case when weight_logged_kg is not null then local_date end), 1) as weight_end,
         round(avg(calories_in), 0) as avg_calories_in, round(avg(mood), 1) as avg_mood,
         max(cast(is_synthetic as int)) = 1 as is_synthetic
  from {{ ref('gold_daily_health') }} group by 1
),
prev as (
  select *,
    avg(avg_steps) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_steps,
    avg(avg_sleep_hours) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_sleep,
    avg(avg_resting_hr) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_resting_hr,
    avg(avg_stress) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_stress,
    avg(avg_longest_sitting_min) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_sitting,
    avg(workouts) over (order by week_start rows between 4 preceding and 1 preceding) as prev4_workouts
  from w
)
select week_start, days_with_data, avg_steps, total_steps, days_steps_goal, avg_sleep_hours, days_sleep_goal,
       avg_deep_min, avg_rem_min, bedtime_std_min, avg_resting_hr, avg_hr, avg_stress, avg_spo2, min_spo2,
       workouts, workout_min, walks, walk_min, avg_inactive_hours, avg_longest_sitting_min, long_sitting_spells, hr_alerts,
       weight_start, weight_end, round(weight_end - weight_start, 1) as weight_change, avg_calories_in, avg_mood,
       round(avg_steps - prev4_steps, 0) as steps_vs_prev4, round(avg_sleep_hours - prev4_sleep, 2) as sleep_vs_prev4,
       round(avg_resting_hr - prev4_resting_hr, 1) as resting_hr_vs_prev4, round(avg_stress - prev4_stress, 1) as stress_vs_prev4,
       round(avg_longest_sitting_min - prev4_sitting, 0) as sitting_vs_prev4, round(workouts - prev4_workouts, 1) as workouts_vs_prev4,
       is_synthetic
from prev
