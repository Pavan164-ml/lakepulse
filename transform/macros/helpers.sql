{# ---- Reading bronze ---------------------------------------------------------------
   Bronze keeps Samsung CSV rows as a map of strings (record['column']) so a new Samsung column
   never breaks loading. These macros type the values. They are ANSI-safe (try_*), so a bad value
   becomes NULL instead of failing the run. #}

{% macro rec(col) -%} record['{{ col }}'] {%- endmacro %}

{% macro num(expr) -%} try_cast(nullif(trim({{ expr }}), '') as double) {%- endmacro %}

{# Samsung's "0 means missing" (stress score, efficiency...): explicit, never silent. #}
{% macro num0(expr) -%} nullif({{ num(expr) }}, 0) {%- endmacro %}

{# Epoch milliseconds, or a UTC string such as 2026-12-01 01:30:00.000 / 2026-12-01T01:30:00Z #}
{% macro parse_ts(expr) -%}
  case
    when {{ expr }} rlike '^-?[0-9]{11,}$' then timestamp_millis(cast({{ expr }} as bigint))
    else try_to_timestamp(substr(replace(replace({{ expr }}, 'T', ' '), 'Z', ''), 1, 19), 'yyyy-MM-dd HH:mm:ss')
  end
{%- endmacro %}

{# 'UTC+0530' (Samsung) or '+05:30' (Health Connect) -> minutes east of UTC #}
{% macro offset_minutes(expr) -%}
  case
    when {{ expr }} rlike '^UTC[+-][0-9]{4}$' then
      (case when substr({{ expr }}, 4, 1) = '-' then -1 else 1 end)
      * (cast(substr({{ expr }}, 5, 2) as int) * 60 + cast(substr({{ expr }}, 7, 2) as int))
    when {{ expr }} rlike '^[+-][0-9]{2}:[0-9]{2}$' then
      (case when substr({{ expr }}, 1, 1) = '-' then -1 else 1 end)
      * (cast(substr({{ expr }}, 2, 2) as int) * 60 + cast(substr({{ expr }}, 5, 2) as int))
  end
{%- endmacro %}

{# UTC timestamp -> local wall-clock time, using the row's own offset, else the home timezone #}
{% macro local_ts(utc, offset) -%}
  coalesce(timestampadd(MINUTE, {{ offset_minutes(offset) }}, {{ utc }}),
           from_utc_timestamp({{ utc }}, '{{ var("timezone") }}'))
{%- endmacro %}

{# Samsung day_time: the local calendar day, stored as epoch ms at local midnight (or a date string). #}
{% macro day_of(expr) -%}
  case
    when {{ expr }} rlike '^-?[0-9]{11,}$' then
      to_date(from_utc_timestamp(timestamp_millis(cast({{ expr }} as bigint) + 43200000), '{{ var("timezone") }}'))
    else to_date(substr({{ expr }}, 1, 10))
  end
{%- endmacro %}

{# Source priority when the same reading arrives twice: manual entry > export > phone sync #}
{% macro source_rank(col='source') -%}
  case {{ col }} when 'manual' then 0 when 'samsung_export' then 1 when 'health_connect' then 2 else 9 end
{%- endmacro %}

{% macro minutes_between(a, b) -%} ((unix_timestamp({{ b }}) - unix_timestamp({{ a }})) / 60.0) {%- endmacro %}

{# Health Connect payload field #}
{% macro jf(name) -%} get_json_object(payload, '$.{{ name }}') {%- endmacro %}

{# Latest version of each Samsung record (D6: dedupe on datauuid, keep the newest update_time). #}
{% macro samsung_latest(metric) -%}
  select * from (
    select b.*, row_number() over (
             partition by coalesce(record['datauuid'], concat_ws('|', metric, record['deviceuuid'],
                                   record['start_time'], record['end_time'], record['day_time']))
             order by {{ num("record['update_time']") }} desc nulls last, ingested_at desc) as _lrn
    from {{ source('bronze', 'bronze_samsung') }} b
    where metric = '{{ metric }}'
  ) where _lrn = 1
{%- endmacro %}

{% macro json_rows(metric, link_column) -%}
  select * from {{ source('bronze', 'bronze_samsung_json') }}
  where metric = '{{ metric }}' and link_column = '{{ link_column }}'
{%- endmacro %}

{# Samsung time columns -> <name>_utc and <name>_local #}
{% macro s_time(col, name) -%}
  {{ parse_ts(rec(col)) }} as {{ name }}_utc,
  {{ local_ts(parse_ts(rec(col)), rec('time_offset')) }} as {{ name }}_local
{%- endmacro %}

{% macro h_time(field, name) -%}
  {{ parse_ts(jf(field)) }} as {{ name }}_utc,
  {{ local_ts(parse_ts(jf(field)), jf('zoneOffset')) }} as {{ name }}_local
{%- endmacro %}

{# epoch-ms field inside a JSON bin -> local time, using the parent row's offset #}
{% macro ms_local(ms, offset='time_offset') -%}
  {{ local_ts('timestamp_millis(cast(' ~ ms ~ ' as bigint))', offset) }}
{%- endmacro %}

{% macro hc(types) -%}
  select * from {{ source('bronze', 'bronze_health_connect') }}
  where record_type in ({% for t in types %}'{{ t }}'{% if not loop.last %}, {% endif %}{% endfor %})
{%- endmacro %}

{# Keep the best row per key: manual > export > phone, then the newest load #}
{% macro dedupe(relation, keys, extra_order='') -%}
  select * from (
    select *, row_number() over (partition by {{ keys }}
                                 order by {{ source_rank() }}{% if extra_order %}, {{ extra_order }}{% endif %}, ingested_at desc) as _rn
    from {{ relation }}
  ) where _rn = 1
{%- endmacro %}
