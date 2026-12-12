-- Daily wellness score (how the day went against your goals) and morning readiness score (how
-- recovered you look when you wake up). Wellness insights, not diagnosis. Each part is 0-100 and a
-- missing part is left out of the average rather than counted as zero.
with d as (select * from {{ ref('gold_daily_health') }}),
-- compare like with like: the overnight low against its own baseline, else the daytime low against its own
rhr as (
  select local_date, overnight_low_hr as night_value, daytime_low_hr as day_value,
    percentile_approx(overnight_low_hr, 0.5) over (order by datediff(local_date, date'2000-01-01')
      range between {{ var('baseline_days') }} preceding and 1 preceding) as night_base,
    percentile_approx(daytime_low_hr, 0.5) over (order by datediff(local_date, date'2000-01-01')
      range between {{ var('baseline_days') }} preceding and 1 preceding) as day_base
  from d
),
yday as (select date_add(local_date, 1) as local_date, workout_min as yday_workout_min, steps as yday_steps from d),
parts as (
  select d.local_date, d.is_synthetic, d.synthetic_parts,
    -- wellness parts
    least(d.steps / {{ var('steps_goal') }}, 1.0) * 100 as steps_part,
    least(d.sleep_hours / {{ var('sleep_hours_goal') }}, 1.0) * 100 as sleep_part,
    least(d.active_hours / {{ var('active_hours_target') }}, 1.0) * 100 as spread_part,
    case when d.longest_sitting_min is null then null
         when d.longest_sitting_min <= {{ var('max_sitting_minutes') }} then 100.0
         else greatest(0.0, 100.0 - (d.longest_sitting_min - {{ var('max_sitting_minutes') }})) end as sitting_part,
    case when d.avg_stress is not null then greatest(0.0, least(100.0, 100.0 - d.avg_stress)) end as stress_part,
    -- readiness parts
    coalesce(d.sleep_score, d.sleep_efficiency) as quality_part,
    case when d.overnight_dip_pct is not null then greatest(0.0, least(d.overnight_dip_pct / 15.0, 1.0)) * 100 end as dip_part,
    case when r.night_value is not null and r.night_base is not null
           then greatest(0.0, least(100.0, 100.0 - 12.5 * greatest(r.night_value - r.night_base, 0)))
         when r.day_value is not null and r.day_base is not null
           then greatest(0.0, least(100.0, 100.0 - 12.5 * greatest(r.day_value - r.day_base, 0))) end as recovery_part,
    greatest(0.0, 100.0 - 10.0 * coalesce(d.sleep_debt_7d_hours, 0)) as debt_part,
    d.resting_hr, coalesce(r.night_base, r.day_base) as rhr_baseline, d.overnight_dip_pct, d.sleep_hours, d.sleep_debt_7d_hours, y.yday_workout_min
  from d left join rhr r on r.local_date = d.local_date left join yday y on y.local_date = d.local_date
),
scored as (
  select *,
    (coalesce(steps_part, 0) + coalesce(sleep_part, 0) + coalesce(spread_part, 0) + coalesce(sitting_part, 0) + coalesce(stress_part, 0))
      / nullif((case when steps_part is not null then 1 else 0 end) + (case when sleep_part is not null then 1 else 0 end)
             + (case when spread_part is not null then 1 else 0 end) + (case when sitting_part is not null then 1 else 0 end)
             + (case when stress_part is not null then 1 else 0 end), 0) as wellness_raw,
    (coalesce(sleep_part, 0) * 30 + coalesce(quality_part, 0) * 15 + coalesce(dip_part, 0) * 20
       + coalesce(recovery_part, 0) * 25 + coalesce(debt_part, 0) * 10)
      / nullif((case when sleep_part is not null then 30 else 0 end) + (case when quality_part is not null then 15 else 0 end)
             + (case when dip_part is not null then 20 else 0 end) + (case when recovery_part is not null then 25 else 0 end)
             + (case when sleep_part is not null then 10 else 0 end), 0) as readiness_raw
  from parts
)
select local_date, round(wellness_raw) as wellness_score, round(readiness_raw) as readiness_score,
       case when readiness_raw >= 75 then 'ready' when readiness_raw >= 50 then 'steady' when readiness_raw is not null then 'easy' end
         as readiness_band,
       round(steps_part) as steps_part, round(sleep_part) as sleep_part, round(spread_part) as spread_part,
       round(sitting_part) as sitting_part, round(stress_part) as stress_part, round(quality_part) as sleep_quality_part,
       round(dip_part) as overnight_dip_part, round(recovery_part) as recovery_part, round(debt_part) as sleep_debt_part,
       resting_hr, rhr_baseline as resting_hr_baseline, overnight_dip_pct, sleep_hours, sleep_debt_7d_hours,
       yday_workout_min, synthetic_parts, is_synthetic
from scored
