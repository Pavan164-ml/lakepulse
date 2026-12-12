select {{ s_time('start_time', 'ts') }}, to_date({{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as local_date,
       {{ num(rec('amount')) }} as ml, source
from ({{ samsung_latest('water') }})
where record['start_time'] is not null
