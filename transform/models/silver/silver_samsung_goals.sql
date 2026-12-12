-- Goals set inside Samsung Health (bedtime, wake time, food), newest first. Your PulseLake goals
-- live in conf/config.yml; these are shown next to them.
select 'bed_time' as goal, {{ num(rec('bed_time')) }} / 60000.0 as value, 'minutes_after_midnight' as unit,
       {{ parse_ts(rec('set_time')) }} as set_utc, source
from ({{ samsung_latest('sleep_goal') }})
union all
select 'wake_up_time', {{ num(rec('wake_up_time')) }} / 60000.0, 'minutes_after_midnight', {{ parse_ts(rec('set_time')) }}, source
from ({{ samsung_latest('sleep_goal') }})
union all
select concat('food_', coalesce(record['goal_type'], 'goal')), {{ num(rec('goal_value')) }}, 'kcal',
       {{ parse_ts(rec('set_time')) }}, source
from ({{ samsung_latest('food_goal') }})
