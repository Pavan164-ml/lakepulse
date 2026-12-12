-- Weight, height, body composition and BMI from Samsung, the phone sync and manual entries.
with samsung as (
  select source, ingested_at, {{ s_time('start_time', 'ts') }},
         {{ num0(rec('weight')) }} as weight_kg, {{ num0(rec('height')) }} as height_cm,
         {{ num0(rec('body_fat')) }} as body_fat_pct, {{ num0(rec('skeletal_muscle_mass')) }} as skeletal_muscle_kg,
         {{ num0(rec('muscle_mass')) }} as muscle_mass_kg, {{ num0(rec('basal_metabolic_rate')) }} as bmr_kcal,
         {{ num0(rec('total_body_water')) }} as body_water_kg
  from {{ source('bronze', 'bronze_samsung') }}
  where metric in ('weight', 'height')
),
phone as (
  select source, ingested_at, {{ h_time('time', 'ts') }},
         {{ num(jf('kg')) }} as weight_kg, {{ num(jf('meters')) }} * 100 as height_cm,
         {{ num(jf('bodyFatPct')) }} as body_fat_pct, cast(null as double) as skeletal_muscle_kg,
         cast(null as double) as muscle_mass_kg, cast(null as double) as bmr_kcal, cast(null as double) as body_water_kg
  from ({{ hc(['Weight', 'Height']) }})
),
k as (
  select *, concat_ws('|', cast(date_trunc('minute', ts_utc) as string), cast(weight_kg is null as string)) as k
  from (select * from samsung union all select * from phone) where ts_utc is not null
),
best as ({{ dedupe('k', 'k') }}),
carried as (
  select *, coalesce(last(height_cm, true) over (order by ts_utc rows between unbounded preceding and current row),
                     {{ var('height_cm') if var('height_cm') else 'cast(null as double)' }}) as height_known
  from best where _rn = 1
)
select ts_utc, ts_local, to_date(ts_local) as local_date, weight_kg, height_known as height_cm,
       body_fat_pct, skeletal_muscle_kg, muscle_mass_kg, bmr_kcal, body_water_kg,
       round(weight_kg / pow(height_known / 100.0, 2), 1) as bmi, source
from carried where weight_kg is not null
