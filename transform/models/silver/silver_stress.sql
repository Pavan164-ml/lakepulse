-- Hourly stress summaries from the watch. A score of 0 means "no valid reading" (spec D6).
with rows as (
  select source, ingested_at, {{ s_time('start_time', 'ts') }},
         {{ num0("coalesce(record['score'], record['stress'])") }} as score,
         {{ num0(rec('min')) }} as min_score, {{ num0(rec('max')) }} as max_score
  from ({{ samsung_latest('stress') }})
),
k as (select *, date_trunc('minute', ts_utc) as k from rows where ts_utc is not null and score between 1 and 100),
best as ({{ dedupe('k', 'k') }})
select ts_utc, ts_local, to_date(ts_local) as local_date, hour(ts_local) as hour, score, min_score, max_score, source
from best where _rn = 1
