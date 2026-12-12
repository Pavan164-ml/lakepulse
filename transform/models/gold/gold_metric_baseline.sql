-- Your own normal for each metric: the median and spread of the previous {{ var('baseline_days') }} days
-- (today excluded), how far today sits from it, and whether that is unusual (beyond
-- ±{{ var('anomaly_sd') }} standard deviations, with at least 10 days of history).
{# metric -> which side counts as unusual: low, high, both, or none (trend-only metrics like weight) #}
{% set metrics = {'steps': 'low', 'sleep_hours': 'low', 'resting_hr': 'high', 'overnight_low_hr': 'high',
                  'daytime_low_hr': 'high', 'avg_hr': 'both', 'avg_stress': 'high', 'avg_spo2': 'low',
                  'active_hours': 'low', 'longest_sitting_min': 'high', 'deep_min': 'low', 'weight_kg': 'none',
                  'overnight_dip_pct': 'low', 'calories_in': 'none', 'wellness_score': 'low',
                  'readiness_score': 'low'} %}
with long as (
  {% for m, side in metrics.items() %}
  select local_date, '{{ m }}' as metric, '{{ side }}' as unusual_side, cast({{ m }} as double) as value, is_synthetic
  from {{ ref('gold_daily_health') if m not in ('wellness_score', 'readiness_score') else ref('gold_wellness_daily') }}
  where {{ m }} is not null
  {% if not loop.last %}union all{% endif %}
  {% endfor %}
),
b as (
  select *, datediff(local_date, date'2000-01-01') as d from long
),
w as (
  select local_date, metric, unusual_side, value, is_synthetic,
    percentile_approx(value, 0.5) over (partition by metric order by d range between {{ var('baseline_days') }} preceding and 1 preceding) as baseline_median,
    avg(value) over (partition by metric order by d range between {{ var('baseline_days') }} preceding and 1 preceding) as baseline_mean,
    stddev(value) over (partition by metric order by d range between {{ var('baseline_days') }} preceding and 1 preceding) as baseline_sd,
    count(value) over (partition by metric order by d range between {{ var('baseline_days') }} preceding and 1 preceding) as baseline_days
  from b
)
select local_date, metric, value, round(baseline_median, 2) as baseline_median, round(baseline_sd, 2) as baseline_sd,
       baseline_days,
       case when baseline_sd > 0 then round((value - baseline_mean) / baseline_sd, 2) end as z_score,
       case when baseline_days < 10 or not baseline_sd > 0 then null
            when value > baseline_mean then 'high' else 'low' end as direction,
       coalesce(baseline_days >= 10 and baseline_sd > 0 and abs((value - baseline_mean) / baseline_sd) > {{ var('anomaly_sd') }}
                and (unusual_side = 'both' or (unusual_side = 'high' and value > baseline_mean)
                     or (unusual_side = 'low' and value < baseline_mean)), false) as is_anomaly,
       is_synthetic
from w
