-- Each logged lunch or dinner: did you walk 15-60 minutes after it, and how did the next hours go?
with meals as (
  select ts_local as meal_local, local_date, meal, kcal from {{ ref('silver_nutrition') }}
  where meal in ('lunch', 'dinner')
),
steps as (
  select start_local, steps from {{ ref('silver_steps_10min') }}
  union all
  select s.start_local, s.steps from {{ ref('silver_steps') }} s
  left anti join (select distinct local_date from {{ ref('silver_steps_10min') }}) d on d.local_date = s.local_date
),
walk as (
  select m.meal_local, sum(s.steps) as steps_15_60
  from meals m join steps s on s.start_local >= timestampadd(MINUTE, 15, m.meal_local)
                           and s.start_local < timestampadd(MINUTE, 60, m.meal_local)
  group by 1
),
after_hr as (
  select m.meal_local, round(avg(h.bpm), 1) as avg_hr_1_3h
  from meals m join {{ ref('silver_heart_rate') }} h
    on h.ts_local >= timestampadd(MINUTE, 60, m.meal_local) and h.ts_local < timestampadd(MINUTE, 180, m.meal_local)
  group by 1
),
after_stress as (
  select m.meal_local, round(avg(t.score), 1) as avg_stress_1_3h, max(t.is_synthetic) as is_synthetic
  from meals m join {{ ref('silver_stress_minute') }} t
    on t.ts_local >= timestampadd(MINUTE, 60, m.meal_local) and t.ts_local < timestampadd(MINUTE, 180, m.meal_local)
  group by 1
)
select m.local_date, m.meal_local, m.meal, m.kcal, coalesce(w.steps_15_60, 0) as steps_15_60,
       coalesce(w.steps_15_60, 0) >= {{ var('meal_walk_min_steps') }} as walked,
       h.avg_hr_1_3h, s.avg_stress_1_3h, coalesce(s.is_synthetic, false) as is_synthetic
from meals m
left join walk w on w.meal_local = m.meal_local
left join after_hr h on h.meal_local = m.meal_local
left join after_stress s on s.meal_local = m.meal_local
