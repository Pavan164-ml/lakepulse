-- Sitting stretches during waking hours. The waking window is cut into fixed buckets (default 15
-- minutes); a bucket with almost no steps counts as sitting unless you were asleep; back-to-back
-- sitting buckets form one block. Today only counts up to the last reading.
-- A bucket with no heart-rate reading means the watch was off, so it is not counted as sitting.
-- Days with no heart rate at all cannot be judged this way and keep the steps-only rule.
{% set bucket = var('sitting_bucket_minutes') %}
{% set start_h = var('waking_start_hour') %}
{% set n = ((var('waking_end_hour') - start_h) * 60 / bucket) | int %}
with step_src as (
  select local_date, start_local, steps, false as is_synthetic from {{ ref('silver_steps') }}
  union all
  select s.local_date, s.start_local, s.steps, s.is_synthetic
  from {{ ref('silver_steps_10min') }} s
  left anti join (select distinct local_date from {{ ref('silver_steps') }}) d on d.local_date = s.local_date
),
days as (
  select local_date, max(start_local) as last_seen, max(is_synthetic) as is_synthetic from step_src group by local_date
),
days2 as (
  select local_date, is_synthetic,
         case when local_date = max(local_date) over () then last_seen
              else timestampadd(DAY, 1, cast(local_date as timestamp)) end as last_seen
  from days
),
spine as (
  select * from (
    select local_date, is_synthetic, last_seen, b,
           timestampadd(MINUTE, b * {{ bucket }} + {{ start_h * 60 }}, cast(local_date as timestamp)) as bucket_start
    from (select *, explode(sequence(0, {{ n - 1 }})) as b from days2) x
  ) where bucket_start < last_seen
),
binned as (
  select local_date,
         cast(floor((hour(start_local) * 60 + minute(start_local) - {{ start_h * 60 }}) / {{ bucket }}) as int) as b,
         sum(steps) as steps
  from step_src group by 1, 2
),
asleep as (
  select distinct sp.local_date, sp.b
  from spine sp join {{ ref('silver_sleep_sessions') }} s
    on sp.bucket_start < s.end_local and timestampadd(MINUTE, {{ bucket }}, sp.bucket_start) > s.start_local
),
worn as (
  select distinct local_date,
         cast(floor((hour(ts_local) * 60 + minute(ts_local) - {{ start_h * 60 }}) / {{ bucket }}) as int) as b
  from {{ ref('silver_heart_rate') }}
),
worn_days as (select distinct local_date from worn),
grid as (
  select sp.local_date, sp.b, sp.bucket_start, sp.is_synthetic, coalesce(bn.steps, 0) as steps,
         (coalesce(bn.steps, 0) < {{ var('sitting_bucket_max_steps') }} and a.b is null
          and (w.b is not null or wd.local_date is null)) as sitting
  from spine sp
  left join binned bn on bn.local_date = sp.local_date and bn.b = sp.b
  left join asleep a on a.local_date = sp.local_date and a.b = sp.b
  left join worn w on w.local_date = sp.local_date and w.b = sp.b
  left join worn_days wd on wd.local_date = sp.local_date
),
islands as (
  select *, b - sum(cast(sitting as int)) over (partition by local_date order by b rows between unbounded preceding and current row) as grp
  from grid
)
select local_date, min(bucket_start) as start_local,
       timestampadd(MINUTE, {{ bucket }}, max(bucket_start)) as end_local,
       count(*) * {{ bucket }} as minutes, sum(steps) as steps,
       hour(min(bucket_start)) as start_hour, date_format(local_date, 'EEE') as weekday,
       dayofweek(local_date) in (1, 7) as is_weekend,
       count(*) * {{ bucket }} > {{ var('max_sitting_minutes') }} as is_long, max(is_synthetic) as is_synthetic
from islands where sitting
group by local_date, grp
