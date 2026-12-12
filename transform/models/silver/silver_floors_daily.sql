select {{ day_of(rec('day_time')) }} as local_date, {{ num(rec('floor_count')) }} as floors, source
from ({{ samsung_latest('floors_day') }})
where record['day_time'] is not null
