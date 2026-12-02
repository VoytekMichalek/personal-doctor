from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
from urllib.parse import urlencode

from sqlalchemy import func, select

from .db import Record
from .views import nested

PERIODS = {"7d": (7, "7 days"), "30d": (30, "30 days"), "90d": (90, "90 days"), "1y": (365, "1 year")}
GROUPINGS = {"day": "Day", "week": "Week", "month": "Month", "year": "Year"}
GROUPING_LIMITS = {"day": 100, "week": 700, "month": 3650, "year": float("inf")}
SPORT_GROUPS = {
    "running": (
        "Running",
        {
            "running",
            "trail_running",
            "treadmill_running",
            "track_running",
            "indoor_running",
            "street_running",
            "ultra_run",
            "virtual_run",
            "virtual_running",
            "obstacle_run",
        },
    ),
    "cycling": (
        "Cycling",
        {
            "cycling",
            "road_biking",
            "mountain_biking",
            "gravel_cycling",
            "cyclocross",
            "track_cycling",
            "indoor_cycling",
            "virtual_ride",
            "bmx",
            "e_bike_fitness",
            "e_bike_mountain",
            "e_bike_road",
            "handcycling",
            "indoor_handcycling",
            "downhill_biking",
        },
    ),
    "walking": ("Walking & hiking", {"walking", "hiking", "indoor_walking", "speed_walking"}),
    "swimming": ("Swimming", {"swimming", "lap_swimming", "open_water_swimming"}),
}
ZONE_FIELDS = tuple(f"hrTimeInZone_{i}" for i in range(1, 6))
PAGE_SIZE = 30
EARLIEST_DATE = date(1900, 1, 1)


def measure(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0:
        return value
    return 0


def duration_text(seconds):
    if 0 < seconds < 60:
        return f"{round(seconds):.0f}s"
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours:,}h {minutes:02d}m" if hours else f"{minutes}m"


def zone_breakdown(times):
    total = sum(times)
    return [
        {"number": number, "time": duration_text(seconds), "share": seconds / total if total else 0}
        for number, seconds in enumerate(times, start=1)
    ]


def activity_zones(activity, detail):
    times = [measure(activity.get(field)) for field in ZONE_FIELDS]
    if not any(times):
        times = [measure(nested(detail, "summaryDTO", field)) for field in ZONE_FIELDS]
    return zone_breakdown(times) if any(times) else []


def activity_url(**params):
    query = urlencode({key: value for key, value in params.items() if value is not None and value != ""})
    return f"/activities?{query}" if query else "/activities"


def short_date(day):
    return f"{day.day} {day:%b}"


def date_range(start, end):
    if start == end:
        return f"{short_date(start)} {start.year}"
    first = short_date(start) if start.year == end.year else f"{short_date(start)} {start.year}"
    return f"{first} – {short_date(end)} {end.year}"


def bucket_start(day, grouping):
    if grouping == "week":
        return day - timedelta(days=day.weekday())
    if grouping == "month":
        return day.replace(day=1)
    if grouping == "year":
        return day.replace(month=1, day=1)
    return day


def next_bucket(day, grouping):
    if grouping == "week":
        return day + timedelta(days=7)
    if grouping == "month":
        return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    if grouping == "year":
        return day.replace(year=day.year + 1)
    return day + timedelta(days=1)


def bucket_label(day, grouping):
    if grouping == "year":
        return str(day.year)
    if grouping == "month":
        return day.strftime("%b ’%y")
    return short_date(day)


def totals():
    return {"count": 0, "distance": 0, "duration": 0, "zones": [0] * 5, "with_zones": 0}


def add_activity(stats, distance, duration, zones):
    stats["count"] += 1
    stats["distance"] += distance / 1000
    stats["duration"] += duration
    if any(zones):
        stats["with_zones"] += 1
        for index, seconds in enumerate(zones):
            stats["zones"][index] += seconds


def activity_history(session, today, params, page):
    kind = Record.payload["activityType"]["typeKey"].as_string()
    conditions = [Record.dataset == "activities"]
    first_day, last_day = session.execute(
        select(func.min(Record.day), func.max(Record.day)).where(*conditions)
    ).one()
    first = date.fromisoformat(first_day) if first_day else None
    last = date.fromisoformat(last_day) if last_day else None
    today = max(today, last) if last else today
    kinds = sorted(
        value
        for value in session.scalars(select(kind).where(*conditions).distinct())
        if isinstance(value, str)
    )
    groups = {name: (label, keys.intersection(kinds)) for name, (label, keys) in SPORT_GROUPS.items()}
    sports = {
        "": "All sports",
        **{f"group:{name}": label for name, (label, keys) in groups.items() if keys},
        **{value: value.replace("_", " ").title() for value in kinds},
    }
    sport = params.get("sport", "")
    if sport not in sports:
        sport = ""
    if sport.startswith("group:"):
        conditions.append(kind.in_(sorted(groups[sport.removeprefix("group:")][1])))
    elif sport:
        conditions.append(kind == sport)

    period = params.get("period", "all")
    period = period if period in PERIODS or period == "custom" else "all"
    all_start, all_end = first or today - timedelta(days=29), last or today
    start, end = all_start, all_end
    if period in PERIODS:
        start, end = today - timedelta(days=PERIODS[period][0] - 1), today
    error = None
    if "start" in params or "end" in params or period == "custom":
        try:
            requested_start = date.fromisoformat(params.get("start", ""))
            requested_end = date.fromisoformat(params.get("end", ""))
        except ValueError:
            error = "Enter both dates."
        else:
            if requested_start > requested_end:
                error = "The start date must be on or before the end date."
            elif requested_end > today or requested_start < EARLIEST_DATE:
                error = "Choose dates between 1900 and today."
            else:
                start, end = requested_start, requested_end
                if period == "all" and (start, end) != (all_start, all_end):
                    period = "custom"
                if period in PERIODS and (end - start).days + 1 != PERIODS[period][0]:
                    period = "custom"
        if error and period == "custom":
            period = "all"

    if period != "all":
        conditions.extend([Record.day >= str(start), Record.day <= str(end)])
    span = (end - start).days + 1
    grouping_options = {value: label for value, label in GROUPINGS.items() if span <= GROUPING_LIMITS[value]}
    bucket = params.get("bucket", "auto")
    bucket = bucket if bucket in grouping_options else "auto"
    grouping = (
        bucket
        if bucket != "auto"
        else ("day" if span <= 31 else "week" if span <= 150 else "month" if span <= 1100 else "year")
    )
    filters = {"sport": sport, "bucket": bucket if bucket != "auto" else None}
    range_query = {"start": start, "end": end} if period != "all" else {}
    current_query = dict(filters, period=period, **range_query)

    def period_url(first_date, last_date, period=period):
        return activity_url(**filters, period=period, start=first_date, end=last_date)

    previous = following = None
    if period != "all":
        if first and start > first:
            earlier_start = date.fromordinal(max(EARLIEST_DATE.toordinal(), start.toordinal() - span))
            previous = period_url(earlier_start, start - timedelta(days=1))
        if end < today:
            later_end = date.fromordinal(min(today.toordinal(), end.toordinal() + span))
            following = period_url(later_end - timedelta(days=span - 1), later_end)

    by_bucket = defaultdict(totals)
    summary = totals()
    missing_dates = 0
    projection = [Record.day, Record.payload["distance"], Record.payload["duration"]]
    projection.extend(Record.payload[field] for field in ZONE_FIELDS)
    for day, distance, seconds, *zones in session.execute(select(*projection).where(*conditions)):
        distance, seconds = measure(distance), measure(seconds)
        zones = [measure(value) for value in zones]
        add_activity(summary, distance, seconds, zones)
        if day:
            add_activity(by_bucket[bucket_start(date.fromisoformat(day), grouping)], distance, seconds, zones)
        else:
            missing_dates += 1

    series = []
    cursor = bucket_start(start, grouping)
    while cursor <= end:
        # The last bucket can end at the visible range boundary.
        following_bucket = next_bucket(cursor, grouping)
        left, right = max(start, cursor), min(end, following_bucket - timedelta(days=1))
        series.append(
            dict(
                by_bucket[cursor],
                label=bucket_label(left, grouping),
                range=date_range(left, right),
                url=f"{period_url(left, right, 'custom')}#activity-archive",
            )
        )
        cursor = following_bucket

    pages = max(1, (summary["count"] + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(page, pages))
    rows = session.scalars(
        select(Record)
        .where(*conditions)
        .order_by(Record.day.desc().nulls_last(), Record.key.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()
    back = f"{activity_url(**current_query, page=page if page > 1 else None)}#activity-archive"
    return dict(
        activities=rows,
        activity_urls={row.key: f"/activities/{row.key}?{urlencode({'back': back})}" for row in rows},
        page_number=page,
        pages=pages,
        row_start=(page - 1) * PAGE_SIZE + 1,
        row_end=min(page * PAGE_SIZE, summary["count"]),
        previous_page=f"{activity_url(**current_query, page=page - 1)}#activity-archive"
        if page > 1
        else None,
        next_page=f"{activity_url(**current_query, page=page + 1)}#activity-archive"
        if page < pages
        else None,
        sport=sport,
        sports=sports,
        period=period,
        presets=[
            (value, label, activity_url(**filters, period=value))
            for value, label in [*((key, label) for key, (_, label) in PERIODS.items()), ("all", "All time")]
        ],
        start=start,
        end=end,
        date_label=date_range(start, end),
        error=error,
        previous_period=previous,
        next_period=following,
        bucket=bucket,
        grouping_options=grouping_options,
        grouping_label=GROUPINGS[grouping].lower(),
        summary=summary,
        missing_dates=missing_dates,
        earliest_date=EARLIEST_DATE,
        series=series,
        zones=zone_breakdown(summary["zones"]),
        duration_text=duration_text,
    )
