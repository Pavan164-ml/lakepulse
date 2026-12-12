-- Heart-rate alerts the watch raised (high or low, against the threshold set in Samsung Health).
select {{ s_time('start_time', 'start') }},
       {{ local_ts(parse_ts(rec('end_time')), rec('time_offset')) }} as end_local,
       to_date({{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as local_date,
       {{ num(rec('threshold')) }} as threshold_bpm,
       {{ num(rec('heart_rate')) }} as bpm, {{ num(rec('min')) }} as min_bpm, {{ num(rec('max')) }} as max_bpm,
       case when {{ num(rec('max')) }} < {{ num(rec('threshold')) }}
              or ({{ num(rec('threshold')) }} <= 60 and {{ num(rec('heart_rate')) }} <= {{ num(rec('threshold')) }})
            then 'low' else 'high' end as direction,
       record['datauuid'] as alert_id, source
from ({{ samsung_latest('hr_alert') }})
where record['start_time'] is not null
