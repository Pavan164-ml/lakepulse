-- One row per evening check-in (mood and energy 1-5, optional tags); values outside 1-5 are dropped.
with raw as (
  select {{ jf('event_id') }} as event_id, to_date({{ jf('local_date') }}) as local_date,
         try_cast({{ jf('mood') }} as int) as mood, try_cast({{ jf('energy') }} as int) as energy,
         {{ jf('tags') }} as tags_json, to_timestamp({{ jf('at') }}) as at,
         coalesce(try_cast({{ jf('synthetic') }} as boolean), false) as is_synthetic, ingested_at
  from ({{ hc(['checkin']) }}) where source = 'habits'
)
select * from (
  select *, row_number() over (partition by event_id order by ingested_at desc) as _rn from raw
  where event_id is not null and local_date is not null
    and mood between 1 and 5 and energy between 1 and 5
) where _rn = 1
