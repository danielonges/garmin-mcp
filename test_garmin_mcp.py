"""Offline checks for the computed logic. Run: uv run python test_garmin_mcp.py"""

import asyncio
from datetime import date, timedelta

from garmin_mcp import build_workout, km, load_flag, mcp, pmc, slim_weather, streams, weekly_trends


def test_pmc():
    rows = pmc({"2026-01-01": 100}, date(2026, 1, 1), date(2026, 1, 3))
    assert rows[0] == {"date": "2026-01-01", "load": 100, "ctl": 2.4, "atl": 14.3, "tsb": 0.0}
    assert rows[1]["tsb"] == round(100 / 42 - 100 / 7, 1)  # form uses yesterday's CTL-ATL
    # constant load converges CTL and ATL to it, TSB to 0
    steady = pmc({(date(2026, 1, 1) + timedelta(n)).isoformat(): 50 for n in range(365)}, date(2026, 1, 1), date(2026, 12, 31))
    assert abs(steady[-1]["ctl"] - 50) < 1 and abs(steady[-1]["tsb"]) < 2


def test_load_flag():
    assert load_flag([{"ctl": 0, "atl": 0}])["flag"] == "no data"
    rows = [{"ctl": 50, "atl": 50}] * 7 + [{"ctl": 52, "atl": 80}]
    assert load_flag(rows) == {"acwr": 1.54, "ramp_7d": 2, "flag": "spike: injury risk up"}


def test_streams():
    d = {"metricDescriptors": [{"metricsIndex": 0, "key": "hr"}, {"metricsIndex": 1, "key": "speed"}],
         "activityDetailMetrics": [{"metrics": [120, 3.1]}, {"metrics": [125, 3.3]}]}
    assert streams(d) == {"hr": [120, 125], "speed": [3.1, 3.3]}


def test_slim_weather():
    w = slim_weather({"temp": 78, "apparentTemp": 86, "dewPoint": 32, "relativeHumidity": 92, "weatherTypeDTO": {"desc": "Light Rain"}})
    assert (w["temp_c"], w["feels_like_c"], w["dew_point_c"], w["conditions"]) == (25.6, 30.0, 0.0, "Light Rain")
    assert slim_weather({}) == slim_weather(None) == slim_weather({"temp": None, "latitude": 0.0}) == {}
    assert round(km((0, 0), (1, 0)), 1) == 111.2  # 1 degree of latitude


def test_weekly_trends():
    acts = [{"startTimeLocal": "2026-12-01 07:00:00", "type": "running", "duration": 3600, "distance": 10000, "activityTrainingLoad": 80},
            {"startTimeLocal": "2026-12-03 07:00:00", "type": "running", "duration": 1800, "distance": 5000}]
    assert weekly_trends(acts) == [{"week": "2026-W49", "sport": "running", "count": 2, "hours": 1.5, "km": 15.0, "load": 80}]


def test_build_workout():
    w = build_workout("5x1k", "running", [
        {"type": "warmup", "duration_s": 600},
        {"type": "repeat", "iterations": 5, "steps": [
            {"type": "interval", "distance_m": 1000, "target": {"type": "pace", "low": "4:00", "high": "4:10"}},
            {"type": "recovery", "duration_s": 90, "target": {"type": "hr_zone", "zone": 1}}]},
        {"type": "cooldown"},
    ])
    s = w["workoutSegments"][0]["workoutSteps"]
    assert [x["stepOrder"] for x in s] == [1, 2, 5] and [x["stepOrder"] for x in s[1]["workoutSteps"]] == [3, 4]
    iv = s[1]["workoutSteps"][0]
    assert iv["endCondition"]["conditionTypeKey"] == "distance" and iv["targetValueOne"] < iv["targetValueTwo"]  # slow first
    assert round(iv["targetValueTwo"], 3) == round(1000 / 240, 3)
    assert s[2]["endCondition"]["conditionTypeKey"] == "lap.button"
    assert w["estimatedDurationInSecs"] == 600 + 5 * 90
    for bad in ({"type": "sprint"}, {"type": "interval", "target": {"type": "rpe"}}):
        try:
            build_workout("x", "running", [bad])
            raise AssertionError("expected ValueError")
        except ValueError:
            pass


def test_tools_registered():
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"garmin_get_activities", "get_pmc_status", "push_workout_to_watch"} <= names, names


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
