-- One row per habit tick or undo from the phone app, de-duplicated on event_id (re-uploads are safe).
with raw as (
  select {{ jf('event_id') }} as event_id, {{ jf('habit_id') }} as habit_id,
         to_date({{ jf('local_date') }}) as local_date, try_cast({{ jf('value') }} as double) as value,
         coalesce({{ jf('action') }}, 'tick') as action, to_timestamp({{ jf('ticked_at') }}) as ticked_at,
         coalesce(try_cast({{ jf('synthetic') }} as boolean), false) as is_synthetic, ingested_at
  from ({{ hc(['habit']) }}) where source = 'habits'
)
select * from (
  select *, row_number() over (partition by event_id order by ingested_at desc) as _rn from raw
  where event_id is not null and habit_id is not null and local_date is not null
) where _rn = 1
