-- Minute stress from the JSON bins. level and flag are Samsung's own bands; they stay here for
-- exploration and are kept out of AI answers until their meaning is confirmed (spec section 6).
select timestamp_millis(b.start_time) as ts_utc, {{ ms_local('b.start_time') }} as ts_local,
       to_date({{ ms_local('b.start_time') }}) as local_date, hour({{ ms_local('b.start_time') }}) as hour,
       b.score, b.score_min, b.score_max, b.level as samsung_level, b.flag as samsung_flag,
       source, is_synthetic
from (
  select *, explode(from_json(payload,
    'array<struct<start_time:bigint,end_time:bigint,score:double,score_min:double,score_max:double,level:int,flag:int>>')) as b
  from ({{ json_rows('stress', 'binning_data') }}) j
) x
where b.score between 1 and 100
