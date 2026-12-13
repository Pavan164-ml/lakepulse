-- One row per day: the latest evening check-in (mood and energy 1-5, tags).
select local_date, mood, energy, tags_json, at, is_synthetic
from (select *, row_number() over (partition by local_date order by at desc, ingested_at desc) as _cr
      from {{ ref('silver_checkins') }}) where _cr = 1
