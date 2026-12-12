select {{ s_time('start_time', 'start') }}, to_date({{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as local_date,
       {{ num(rec('duration')) }} / 60000.0 as duration_min, {{ num(rec('cycle')) }} as cycles, source
from ({{ samsung_latest('breathing') }})
where record['start_time'] is not null
