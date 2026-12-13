-- One row per habit and day with an event: the latest tick or undo wins; streak = consecutive done days.
with latest as (
  select *, row_number() over (partition by habit_id, local_date order by ticked_at desc, ingested_at desc) as _lr
  from {{ ref('silver_habit_events') }}
),
days as (
  select habit_id, local_date, action = 'tick' and coalesce(value, 1) > 0 as done, value, ticked_at, is_synthetic
  from latest where _lr = 1
),
islands as (
  select *, datediff(local_date, date'1970-01-01') - row_number() over (partition by habit_id order by local_date) as grp
  from days where done
)
select concat(d.habit_id, '|', cast(d.local_date as string)) as habit_day, d.habit_id, d.local_date, d.done,
       d.value, d.ticked_at,
       case when d.done then row_number() over (partition by i.habit_id, i.grp order by d.local_date) else 0 end as streak,
       d.is_synthetic
from days d left join islands i on i.habit_id = d.habit_id and i.local_date = d.local_date
