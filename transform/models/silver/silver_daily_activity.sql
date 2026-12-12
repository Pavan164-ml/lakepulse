-- One row per day of Samsung's daily totals, achievement and streak, and the activity summary.
-- step_daily_trend rows with source_type -2 are Samsung's merged total across devices, so they win;
-- otherwise the largest device total is used ("Combined", spec D6).
with rows as (
  select {{ day_of(rec('day_time')) }} as local_date, record['datauuid'] as datauuid,
         coalesce(record['source_type'] = '-2', false) as merged,
         {{ num("coalesce(record['step_count'], record['count'])") }} as steps,
         {{ num(rec('walk_step_count')) }} as walk_steps, {{ num(rec('run_step_count')) }} as run_steps,
         {{ num(rec('distance')) }} as distance_m, {{ num(rec('calorie')) }} as calories,
         {{ num(rec('active_time')) }} / 60000.0 as active_min,
         {{ num0(rec('gait_speed_avg')) }} as gait_speed_mps,
         {{ num0(rec('gait_cadence_avg')) }} as gait_cadence_spm,
         {{ num0(rec('gait_step_length_avg')) }} as gait_step_length_m
  from ({{ samsung_latest('daily_activity') }})
),
best as (
  select * from (
    select *, row_number() over (partition by local_date order by merged desc, steps desc nulls last) as rn from rows
    where local_date is not null
  ) where rn = 1
),
ach as (
  select parent_datauuid as datauuid, a.mNDayStreak as step_streak_days, a.mIsGoalAchieved as samsung_goal_met,
         a.mTarget as samsung_step_target, is_synthetic
  from (select *, from_json(payload, 'struct<mNDayStreak:int,mIsGoalAchieved:boolean,mTarget:int>') as a
        from ({{ json_rows('daily_activity', 'achievement') }}) j) x
),
summ_rows as (
  select {{ day_of(rec('day_time')) }} as local_date, record['datauuid'] as datauuid,
         {{ num(rec('move_hourly_count')) }} as move_hourly_count,
         {{ num(rec('score')) }} as activity_score,
         {{ num(rec('active_time')) }} / 60000.0 as summary_active_min,
         {{ num(rec('exercise_time')) }} / 60000.0 as exercise_min,
         -- 86400000 ms (a full day) means "not measured" in this field
         nullif({{ num(rec('longest_idle_time')) }}, 86400000) / 60000.0 as samsung_longest_idle_min,
         {{ num(rec('longest_active_time')) }} / 60000.0 as samsung_longest_active_min
  from ({{ samsung_latest('activity_summary') }})
),
summ as (
  select * from (select *, row_number() over (partition by local_date order by move_hourly_count desc nulls last) as rn
                 from summ_rows where local_date is not null) where rn = 1
),
extra as (
  select parent_datauuid as datauuid, e.mStreakDayCount as activity_streak_days,
         e.mMostActiveMinutes as most_active_min
  from (select *, from_json(payload, 'struct<mStreakDayCount:int,mMostActiveMinutes:int>') as e
        from ({{ json_rows('activity_summary', 'extra_data') }}) j) x
)
select coalesce(b.local_date, s.local_date) as local_date,
       b.steps, b.walk_steps, b.run_steps, b.distance_m, b.calories,
       greatest(b.active_min, s.summary_active_min) as active_min,
       b.gait_speed_mps, b.gait_cadence_spm, b.gait_step_length_m,
       a.step_streak_days, a.samsung_goal_met, a.samsung_step_target,
       s.move_hourly_count, s.activity_score, s.exercise_min, s.samsung_longest_idle_min,
       s.samsung_longest_active_min, e.activity_streak_days, e.most_active_min,
       coalesce(a.is_synthetic, false) as is_synthetic, 'samsung_export' as source
from best b
full outer join summ s on b.local_date = s.local_date
left join ach a on a.datauuid = b.datauuid
left join extra e on e.datauuid = s.datauuid
