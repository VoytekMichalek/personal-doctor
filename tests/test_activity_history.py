from datetime import date
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from personal_doctor.activity_history import activity_history
from personal_doctor.app import create_app
from personal_doctor.db import Record


def workout(key, day, kind, **measures):
    return Record(
        dataset="activities",
        key=str(key),
        day=day,
        payload={"activityName": f"Workout {key}", "activityType": {"typeKey": kind}, **measures},
    )


def test_activity_chart_groups_and_filters_archived_records(factory):
    with factory.begin() as session:
        session.add_all(
            [
                workout(1, "2026-02-27", "running", distance=5000, duration=1800, hrTimeInZone_2=900),
                workout(2, "2026-03-01", "treadmill_running", distance=3000, duration=1200),
                workout(3, "2026-03-02", "running", distance=6000, duration=2000, hrTimeInZone_3=1200),
                workout(4, "2026-03-02", "virtual_ride", distance=16000, duration=2700, hrTimeInZone_2=1200),
                workout(5, None, "running", distance=1000, duration=300),
            ]
        )
    today = date(2026, 3, 3)
    filters = {"sport": "group:running", "start": "2026-02-27", "end": "2026-03-03", "bucket": "week"}
    with factory() as session:
        result = activity_history(session, today, filters, 1)
        archive = activity_history(session, today, {}, 1)

    assert result["summary"] == {
        "count": 3,
        "distance": 14,
        "duration": 5000,
        "zones": [0, 900, 1200, 0, 0],
        "with_zones": 2,
    }
    assert [point["count"] for point in result["series"]] == [2, 1]
    assert result["series"][0]["range"] == "27 Feb – 1 Mar 2026"
    drilldown = urlsplit(result["series"][0]["url"])
    assert parse_qs(drilldown.query)["sport"] == ["group:running"]
    assert drilldown.fragment == "activity-archive"
    assert [row.key for row in result["activities"]] == ["3", "2", "1"]
    assert archive["summary"]["count"] == 5
    assert archive["missing_dates"] == 1


def test_activity_history_navigation_and_missing_zone_data(engine, settings, factory, monkeypatch):
    settings.local_auth_bypass = True
    monkeypatch.setattr(settings, "today", lambda: date(2026, 3, 3))
    with factory.begin() as session:
        session.add_all(
            [
                workout(1, "2026-03-02", "running", distance=5000, duration=1800, hrTimeInZone_2=900),
                workout(2, "2026-03-03", "strength_training", duration=1800),
            ]
        )
    with TestClient(create_app(settings, engine)) as client:
        response = client.get("/activities?period=7d&sport=group%3Arunning")
        assert response.status_code == 200
        assert "1 of 1 activities have recorded zone time" in response.text
        assert "Workout 1" in response.text
        assert "Workout 2" not in response.text
        result = response.context
        detail_url = result["activity_urls"]["1"]
        detail = client.get(detail_url)
        assert detail.status_code == 200
        assert (
            detail.context["back"]
            == "/activities?sport=group%3Arunning&period=7d&start=2026-02-25&end=2026-03-03#activity-archive"
        )
        assert detail.context["zones"][1]["share"] == 1
        assert "Garmin has no recorded time in heart-rate zones" in client.get("/activities/2").text
        assert client.get("/activities/1?back=https://example.com").context["back"] == "/activities"
        assert (
            "start date must be on or before"
            in client.get("/activities?start=2026-03-03&end=2026-03-02").text
        )
