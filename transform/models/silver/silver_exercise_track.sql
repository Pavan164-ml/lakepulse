-- Minute-by-minute workout track (speed, distance, calories) from the exercise live_data JSON.
select e.session_id, timestamp_millis(b.start_time) as ts_utc, {{ ms_local('b.start_time') }} as ts_local,
       b.speed as speed_mps, b.distance as distance_m, b.calorie as calories, b.segment, x.is_synthetic
from (
  select *, explode(from_json(payload,
    'array<struct<start_time:bigint,calorie:double,distance:double,speed:double,segment:int>>')) as b
  from ({{ json_rows('exercise', 'live_data') }}) j
) x
join {{ ref('silver_exercise') }} e on e.source_id = x.parent_datauuid
where b.start_time is not null
