-- Overnight heart rate per night (dated by wake-up day): the lowest 5-minute average while asleep
-- (a better resting heart rate than the daytime minimum) and the dip from your daytime average.
with main_sleep as (
  select session_id, sleep_date, start_utc, end_utc from {{ ref('silver_sleep_sessions') }} where not is_nap
),
asleep_hr as (
  select s.session_id, s.sleep_date, h.ts_utc, h.bpm, h.is_synthetic
  from main_sleep s join {{ ref('silver_heart_rate') }} h on h.ts_utc >= s.start_utc and h.ts_utc < s.end_utc
),
rolling as (
  select *, avg(bpm) over (partition by session_id order by ts_utc rows between 4 preceding and current row) as avg5,
         count(*) over (partition by session_id order by ts_utc rows between 4 preceding and current row) as n5
  from asleep_hr
),
nightly as (
  select sleep_date, round(min(case when n5 = 5 then avg5 end), 1) as overnight_low_hr,
         round(avg(bpm), 1) as sleeping_avg_hr, count(*) as sleeping_hr_minutes, max(is_synthetic) as is_synthetic
  from rolling group by sleep_date
),
daytime as (
  -- the day before the night: waking-hours average
  select local_date, avg(bpm) as day_avg_hr from {{ ref('silver_heart_rate') }}
  where hour between {{ var('waking_start_hour') }} and {{ var('waking_end_hour') - 1 }}
  group by local_date
)
select n.sleep_date as local_date, n.overnight_low_hr, n.sleeping_avg_hr, n.sleeping_hr_minutes,
       round(d.day_avg_hr, 1) as prev_day_avg_hr,
       round(100.0 * (d.day_avg_hr - n.sleeping_avg_hr) / d.day_avg_hr, 1) as overnight_dip_pct,
       n.is_synthetic
from nightly n left join daytime d on d.local_date = date_sub(n.sleep_date, 1)
where n.sleeping_hr_minutes >= 60
