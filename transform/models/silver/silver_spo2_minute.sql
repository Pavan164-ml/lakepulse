select timestamp_millis(b.start_time) as ts_utc, {{ ms_local('b.start_time') }} as ts_local,
       b.spo2, b.spo2_min, b.spo2_max, parent_datauuid as session_source_id, source, is_synthetic
from (
  select *, explode(from_json(payload,
    'array<struct<start_time:bigint,end_time:bigint,spo2:double,spo2_min:double,spo2_max:double>>')) as b
  from ({{ json_rows('spo2', 'binning') }}) j
) x
where b.spo2 between 70 and 100
