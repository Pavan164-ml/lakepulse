{# Use the schema exactly as configured (personal_os.health), not dbt's "<target>_<custom>" naming. #}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ custom_schema_name | trim if custom_schema_name else target.schema }}
{%- endmacro %}
