-- Kept for older dashboard tiles: steps per hour. New work reads gold_hourly_summary.
{{ config(materialized='view') }}
select local_date, hour, steps, weekday from {{ ref('gold_hourly_summary') }}
