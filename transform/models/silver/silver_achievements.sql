-- Badges and personal bests from Samsung Health.
select 'badge' as kind, record['key'] as name, {{ num(rec('number_of_streak')) }} as value,
       to_date({{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as achieved_on, source
from ({{ samsung_latest('badge') }})
union all
select 'best_record', record['type'], {{ num(rec('value')) }}, to_date({{ parse_ts(rec('date')) }}), source
from ({{ samsung_latest('best_record') }})
