-- Calories burned per day (rest, active, digestion) from calories_burned.details.
select {{ day_of(rec('day_time')) }} as local_date,
       {{ num(rec('rest_calorie')) }} as rest_kcal, {{ num(rec('active_calorie')) }} as active_kcal,
       {{ num(rec('tef_calorie')) }} as digestion_kcal, {{ num(rec('exercise_calories')) }} as exercise_kcal,
       {{ num(rec('active_calories_goal')) }} as active_kcal_goal,
       coalesce({{ num(rec('rest_calorie')) }}, 0) + coalesce({{ num(rec('active_calorie')) }}, 0)
         + coalesce({{ num(rec('tef_calorie')) }}, 0) as total_burned_kcal,
       source
from ({{ samsung_latest('calories') }})
where record['day_time'] is not null
