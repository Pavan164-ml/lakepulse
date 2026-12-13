-- Samsung's own 10-minute step bins from the daily summary (all devices combined).
-- When a day has several summary rows (one per device), the one with the most steps is used.
with days as (
  select parent_datauuid, payload, time_offset, source, is_synthetic
  from ({{ json_rows('daily_activity', 'binning_data') }}) j
),
bins as (
  select parent_datauuid, source, is_synthetic, time_offset, b.*
  from (select *, explode(from_json(payload,
          'array<struct<mStartTime:bigint,mTimeUnit:bigint,mStepCount:double,mWalkStepCount:double,mRunStepCount:double,mDistance:double,mCalorie:double,mSpeed:double,mTotalActiveTime:double>>')) as b
        from days) x
),
local as (
  select *, {{ ms_local('mStartTime') }} as start_local from bins where mStepCount is not null and mStartTime > 0  -- a few bins carry no start time (1970)
),
best as (
  select *, dense_rank() over (partition by to_date(start_local) order by day_steps desc, parent_datauuid) as rk
  from (select *, sum(mStepCount) over (partition by parent_datauuid) as day_steps from local)
)
select start_local, to_date(start_local) as local_date, hour(start_local) as hour,
       (hour(start_local) * 60 + minute(start_local)) div 10 as slot,
       mStepCount as steps, mWalkStepCount as walk_steps, mRunStepCount as run_steps,
       mDistance as distance_m, mCalorie as calories, mSpeed as speed_mps,
       mTotalActiveTime / 1000.0 / 60.0 as active_min, source, is_synthetic
from best where rk = 1
