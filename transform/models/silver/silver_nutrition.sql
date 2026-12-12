-- Meals: nutrition rows (totals per meal), with food_intake as the fallback for meals that only have that.
with n as (
  select {{ s_time('start_time', 'ts') }}, record['meal_type'] as meal_code,
         {{ num(rec('calorie')) }} as kcal, {{ num(rec('protein')) }} as protein_g,
         {{ num(rec('carbohydrate')) }} as carbs_g, {{ num(rec('total_fat')) }} as fat_g,
         {{ num(rec('sugar')) }} as sugar_g, {{ num(rec('sodium')) }} as sodium_mg,
         {{ num(rec('dietary_fiber')) }} as fibre_g, {{ num(rec('caffeine')) }} as caffeine_mg,
         'nutrition' as kind, source
  from ({{ samsung_latest('nutrition') }})
),
fi as (
  select {{ s_time('start_time', 'ts') }}, record['meal_type'] as meal_code, {{ num(rec('calorie')) }} as kcal,
         cast(null as double) as protein_g, cast(null as double) as carbs_g, cast(null as double) as fat_g,
         cast(null as double) as sugar_g, cast(null as double) as sodium_mg, cast(null as double) as fibre_g,
         cast(null as double) as caffeine_mg, 'food_intake' as kind, source
  from ({{ samsung_latest('food_intake') }})
),
fi_only as (
  select fi.* from fi left anti join n on to_date(n.ts_local) = to_date(fi.ts_local) and n.meal_code = fi.meal_code
)
select ts_utc, ts_local, to_date(ts_local) as local_date, hour(ts_local) as hour,
       case meal_code when '100001' then 'breakfast' when '100002' then 'lunch' when '100003' then 'dinner'
                      when '100004' then 'morning_snack' when '100005' then 'afternoon_snack'
                      when '100006' then 'evening_snack' else 'other' end as meal,
       kcal, protein_g, carbs_g, fat_g, sugar_g, sodium_mg, fibre_g, caffeine_mg, kind, source
from (select * from n union all select * from fi_only)
where ts_utc is not null
