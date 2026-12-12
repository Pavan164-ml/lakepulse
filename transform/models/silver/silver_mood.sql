-- Mood check-ins: the 1-5 mood and the emotion / factor codes only. Free-text notes, place and
-- company are never loaded unless privacy.keep_mood_free_text is on, and are never selected here.
select {{ s_time('start_time', 'ts') }}, to_date({{ local_ts(parse_ts(rec('start_time')), rec('time_offset')) }}) as local_date,
       {{ num(rec('mood_type')) }} as mood, record['emotions'] as emotion_codes, record['factors'] as factor_codes, source
from ({{ samsung_latest('mood') }})
where record['start_time'] is not null
