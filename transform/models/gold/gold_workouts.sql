-- Kept for older tiles and the weekly report: the main workout columns. New work reads gold_workout_summary.
{{ config(materialized='view') }}
select session_id, local_date, start_local, end_local, exercise, title, duration_min, calories, avg_hr, max_hr,
       distance_m, sleep_hours_after, day_steps, source
from {{ ref('gold_workout_summary') }}
