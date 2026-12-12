-- Hour-by-hour activity from the activity summary's JSON: did you move this hour, walking and
-- running time and steps. Used for sitting patterns and "replay my day".
with j as (
  select parent_datauuid, time_offset, source, is_synthetic,
         from_json(payload, 'struct<hourlyDataList:array<struct<moveHourly:boolean,startTime:bigint>>,mUnitDataList:array<struct<mStartTime:bigint,walkStep:double,runStep:double,mWalkTime:double,mRunTime:double,mOthersTime:double,exerciseTime:double,mCalorie:double,distance:double,floorCount:double>>>') as e
  from ({{ json_rows('activity_summary', 'extra_data') }}) x
),
hours as (
  select parent_datauuid, time_offset, h.startTime as start_ms, h.moveHourly as moved
  from (select *, explode(e.hourlyDataList) as h from j) y
),
units as (
  select parent_datauuid, time_offset, source, is_synthetic, u.*
  from (select *, explode(e.mUnitDataList) as u from j) y
)
select {{ ms_local('u.mStartTime', 'u.time_offset') }} as hour_start_local,
       to_date({{ ms_local('u.mStartTime', 'u.time_offset') }}) as local_date,
       hour({{ ms_local('u.mStartTime', 'u.time_offset') }}) as hour,
       h.moved, u.walkStep + u.runStep as steps, u.walkStep as walk_steps, u.runStep as run_steps,
       u.mWalkTime / 60000.0 as walk_min, u.mRunTime / 60000.0 as run_min, u.mOthersTime / 60000.0 as other_active_min,
       u.exerciseTime / 60000.0 as exercise_min, u.mCalorie as calories, u.distance as distance_m,
       u.floorCount as floors, u.source, u.is_synthetic
from units u
left join hours h on h.parent_datauuid = u.parent_datauuid and h.start_ms = u.mStartTime
