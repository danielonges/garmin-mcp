"""Personal Garmin Connect MCP server: athletedata's Garmin features, nothing else.

Run `garmin-mcp login` once (stores tokens in ~/.garminconnect), then register
`garmin-mcp` as a stdio MCP server. The server never sees your password.
"""

import functools
import getpass
import math
import os
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from garminconnect import Garmin
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

TOKENS = os.getenv("GARMINTOKENS", "~/.garminconnect")
DOWNLOADS = Path(os.getenv("GARMIN_DOWNLOADS", "~/garmin-activities")).expanduser()

mcp = MCPServer("garmin")
READ = ToolAnnotations(readOnlyHint=True)  # lets clients auto-allow reads, confirm writes


def tool(annotations: ToolAnnotations = READ):
    """mcp.tool that passes error text to the model (the SDK hides non-ToolError messages)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as e:
                raise ToolError(f"{type(e).__name__}: {e}") from e
        return mcp.tool(annotations=annotations)(wrapper)
    return deco
_api: Garmin | None = None


def api() -> Garmin:
    global _api
    if _api is None:
        g = Garmin()
        try:
            g.login(TOKENS)  # loads + refreshes tokens, re-saves them
        except Exception as e:
            raise RuntimeError(f"Garmin login failed ({e}). Run `garmin-mcp login` in a terminal.") from e
        _api = g
    return _api


def _day(d: str | None) -> str:
    return d or date.today().isoformat()


def _days(start: str | None, end: str | None, cap: int = 31) -> list[str]:
    """Inclusive ISO dates from start to end (both default today), capped."""
    e = date.fromisoformat(_day(end))
    s = date.fromisoformat(start) if start else e
    if (e - s).days >= cap:
        raise ValueError(f"range too long: max {cap} days")
    return [(s + timedelta(n)).isoformat() for n in range((e - s).days + 1)]


# --- activities --------------------------------------------------------------

ACTIVITY_FIELDS = (
    "activityId", "activityName", "startTimeLocal", "distance", "duration", "movingDuration",
    "elevationGain", "averageHR", "maxHR", "averageSpeed", "avgPower", "normPower",
    "averageRunningCadenceInStepsPerMinute", "calories", "activityTrainingLoad",
    "aerobicTrainingEffect", "anaerobicTrainingEffect", "vO2MaxValue",
)


def slim_activity(a: dict) -> dict:
    out = {k: a[k] for k in ACTIVITY_FIELDS if a.get(k) is not None}
    out["type"] = (a.get("activityType") or {}).get("typeKey")
    return out


@tool()
def garmin_get_activities(start_date: str, end_date: str | None = None, activity_type: str | None = None) -> list[dict]:
    """List activities between two dates (YYYY-MM-DD), newest first, with key metrics.
    activity_type e.g. running, cycling, swimming, strength_training."""
    acts = api().get_activities_by_date(start_date, _day(end_date), activity_type, "desc")
    return [slim_activity(a) for a in acts]


@tool()
def garmin_get_activity(activity_id: int) -> dict:
    """Full summary of one activity (all Garmin fields)."""
    return api().get_activity(str(activity_id))


def _f_to_c(f: float | None) -> float | None:
    return None if f is None else round((f - 32) * 5 / 9, 1)


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle (haversine) distance between two (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def slim_weather(w: dict | None) -> dict:
    """Garmin weather response -> slim dict; {} when there is no reading (indoor runs come back all-null)."""
    if not w or w.get("temp") is None:
        return {}
    station = w.get("weatherStationDTO") or {}
    return {
        "issued": w.get("issueDate"),
        "temp_c": _f_to_c(w.get("temp")),
        "feels_like_c": _f_to_c(w.get("apparentTemp")),
        "humidity_pct": w.get("relativeHumidity"),
        "dew_point_c": _f_to_c(w.get("dewPoint")),
        "wind_speed": w.get("windSpeed"),  # ponytail: Garmin's raw unit, likely mph (temps are imperial)
        "wind_dir": w.get("windDirectionCompassPoint"),
        "wind_dir_deg": w.get("windDirection"),
        "conditions": (w.get("weatherTypeDTO") or {}).get("desc"),
        "station": station.get("name") or station.get("id"),  # name often blank; id is the WMO station number
    }


@tool()
def garmin_get_activity_weather(activity_id: int) -> dict:
    """Weather-station reading at the activity's start (temp, feels-like, humidity, dew point
    in °C; wind; conditions). Use this for outdoor conditions, not summaryDTO.averageTemperature:
    that comes from the watch's wrist sensor and reads hot from body heat.
    station_distance_km: how far the station is from the run's GPS start (Garmin picks the nearest).
    Returns {} for indoor/treadmill activities (no weather)."""
    g = api()
    raw = g.get_activity_weather(str(activity_id))
    out = slim_weather(raw)
    s = g.get_activity(str(activity_id)).get("summaryDTO", {}) if out else {}
    if s.get("startLatitude") is not None:
        out["station_distance_km"] = round(km((s["startLatitude"], s["startLongitude"]), (raw["latitude"], raw["longitude"])), 1)
    return out


def streams(details: dict) -> dict[str, list]:
    """Garmin's row-major detail metrics -> {metric_key: [values...]}."""
    keys = {m["metricsIndex"]: m["key"] for m in details.get("metricDescriptors", [])}
    rows = [r["metrics"] for r in details.get("activityDetailMetrics", [])]
    return {k: [r[i] if i < len(r) else None for r in rows] for i, k in keys.items()}


@tool()
def garmin_get_activity_details(activity_id: int, max_samples: int = 500) -> dict:
    """Laps/splits plus time-series streams (HR, pace, power, cadence, elevation...)
    for one activity, downsampled to max_samples points (up to ~per-second)."""
    g = api()
    return {
        "laps": g.get_activity_splits(str(activity_id)).get("lapDTOs", []),
        "streams": streams(g.get_activity_details(str(activity_id), maxchart=max_samples, maxpoly=0)),
    }


@tool()
def garmin_download_activity_file(activity_id: int, fmt: str = "ORIGINAL") -> str:
    """Save the raw activity file to disk and return its path.
    fmt: ORIGINAL (zipped FIT), TCX, GPX, KML or CSV."""
    g = api()
    data = g.download_activity(str(activity_id), dl_fmt=Garmin.ActivityDownloadFormat[fmt.upper()])
    ext = "zip" if fmt.upper() == "ORIGINAL" else fmt.lower()
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    path = DOWNLOADS / f"{activity_id}.{ext}"
    path.write_bytes(data)
    return str(path)


# --- sleep, recovery, wellness ----------------------------------------------

@tool()
def garmin_get_sleep(start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Nightly sleep summary (duration, stages, score, overnight SpO2/respiration/HRV
    where supported) for each date in range (max 31 days). Default: last night."""
    g = api()
    return [{"date": d, **(g.get_sleep_data(d).get("dailySleepDTO") or {})} for d in _days(start_date, end_date)]


@tool()
def garmin_get_hrv(start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Overnight HRV summary (last night avg, weekly avg, baseline, status) per date (max 31 days)."""
    g = api()
    return [{"date": d, **((g.get_hrv_data(d) or {}).get("hrvSummary") or {})} for d in _days(start_date, end_date)]


@tool()
def garmin_get_heart_rate(day: str | None = None) -> dict:
    """All-day heart rate for one date: resting/min/max plus intraday samples."""
    return api().get_heart_rates(_day(day))


@tool()
def garmin_get_stress(day: str | None = None) -> dict:
    """All-day stress score (avg/max) plus intraday stress and body battery samples."""
    return api().get_all_day_stress(_day(day))


@tool()
def garmin_get_respiration(day: str | None = None) -> dict:
    """Respiration rate for one date (waking/sleeping averages plus intraday)."""
    return api().get_respiration_data(_day(day))


@tool()
def garmin_get_pulse_ox(day: str | None = None) -> dict:
    """Pulse oximetry (SpO2) for one date, if the watch records it."""
    return api().get_spo2_data(_day(day))


@tool()
def garmin_get_body_battery(start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Body battery charged/drained and levels per date."""
    return api().get_body_battery(_day(start_date), _day(end_date))


@tool()
def garmin_get_body_composition(start_date: str, end_date: str | None = None) -> dict:
    """Weight, BMI, body fat etc. between dates (needs a scale or manual weigh-ins)."""
    return api().get_body_composition(start_date, _day(end_date))


@tool()
def garmin_get_daily_summaries(start_date: str | None = None, end_date: str | None = None) -> dict:
    """Daily totals per date: steps, calories, intensity minutes, floors, RHR, stress, body battery."""
    return api().get_daily_summaries(_day(start_date), _day(end_date))


@tool()
def garmin_get_user_metrics(day: str | None = None) -> dict:
    """VO2max, fitness age, race predictions and lactate threshold as of a date."""
    g, d = api(), _day(day)
    return {
        "vo2max": g.get_max_metrics(d),
        "fitness_age": g.get_fitnessage_data(d),
        "race_predictions": g.get_race_predictions(),
        "lactate_threshold": g.get_lactate_threshold(),
    }


@tool()
def garmin_get_health_snapshot(day: str | None = None) -> list[dict]:
    """Health Snapshot sessions (2-min HR, HRV, SpO2, respiration, stress readings) taken on a date."""
    return api().get_health_snapshots(_day(day))


@tool()
def garmin_get_move_iq(day: str | None = None) -> dict:
    """Auto-detected (Move IQ) activity events for one date."""
    return api().get_all_day_events(_day(day))


# --- Garmin's own training metrics ------------------------------------------

@tool()
def garmin_get_training_readiness(day: str | None = None) -> list[dict]:
    """Garmin Training Readiness score and its factors (sleep, recovery time, HRV, load) for a date."""
    return api().get_training_readiness(_day(day))


@tool()
def garmin_get_training_status(day: str | None = None) -> dict:
    """Garmin Training Status: productive/strained etc., acute:chronic load ratio,
    4-week load balance (low/high aerobic, anaerobic) and VO2max trend."""
    return api().get_training_status(_day(day))


@tool()
def garmin_get_power_curve(start_date: str, end_date: str | None = None, sport: str = "cycling") -> dict:
    """Best power per duration (power curve) over a date range. sport: cycling or running."""
    return api().get_power_curve(start_date, _day(end_date), sport)


@tool()
def garmin_get_pace_curve(start_date: str, end_date: str | None = None, activity_type: str = "running") -> list[dict]:
    """Fastest splits (best times per distance) over a date range."""
    return api().get_fastest_splits(start_date, _day(end_date), activity_type)


@tool()
def garmin_get_personal_records() -> dict:
    """All-time personal records (fastest 1k/5k/10k/HM/M, longest ride, most steps...)."""
    return api().get_personal_record()


# --- computed (cross-tool) ---------------------------------------------------

def pmc(daily_load: dict[str, float], start: date, end: date) -> list[dict]:
    """Performance Management Chart. CTL = 42-day EWMA of load (fitness), ATL = 7-day
    EWMA (fatigue), TSB = yesterday's CTL - ATL (form). Seeded at 0 on `start`."""
    ctl = atl = 0.0
    rows = []
    for n in range((end - start).days + 1):
        d = (start + timedelta(n)).isoformat()
        tsb = ctl - atl
        load = daily_load.get(d, 0.0)
        ctl += (load - ctl) / 42
        atl += (load - atl) / 7
        rows.append({"date": d, "load": round(load), "ctl": round(ctl, 1), "atl": round(atl, 1), "tsb": round(tsb, 1)})
    return rows


def load_flag(rows: list[dict]) -> dict:
    now, week_ago = rows[-1], rows[-8] if len(rows) >= 8 else rows[0]
    acwr = now["atl"] / now["ctl"] if now["ctl"] else None
    # ponytail: textbook ACWR bands (Gabbett); Garmin load is EPOC-based, so TSS-scaled TSB cut-offs don't apply.
    flag = "no data" if acwr is None else "spike: injury risk up" if acwr > 1.5 else "detraining" if acwr < 0.8 else "ok"
    return {"acwr": acwr and round(acwr, 2), "ramp_7d": round(now["ctl"] - week_ago["ctl"], 1), "flag": flag}


@tool()
def get_pmc_status(end_date: str | None = None, days: int = 42) -> dict:
    """Fitness (CTL), fatigue (ATL), form (TSB), 7-day CTL ramp and acute:chronic ratio
    with a load flag, computed from Garmin per-activity training load.
    Returns the last `days` days of the series."""
    end = date.fromisoformat(_day(end_date))
    start = end - timedelta(days + 180)  # ponytail: 180-day warm-up so CTL has converged
    daily: dict[str, float] = defaultdict(float)
    for a in api().get_activities_by_date(start.isoformat(), end.isoformat()):
        daily[a["startTimeLocal"][:10]] += a.get("activityTrainingLoad") or 0
    rows = pmc(daily, start, end)
    return {"today": rows[-1] | load_flag(rows), "series": rows[-days:],
            "note": "Load = Garmin EPOC training load, not TSS; compare trends, not absolute values with TSS tools."}


def weekly_trends(acts: list[dict]) -> list[dict]:
    """Group slim activities into ISO weeks x sport with count, hours, km, load."""
    weeks: dict[tuple, dict] = {}
    for a in acts:
        y, w, _ = date.fromisoformat(a["startTimeLocal"][:10]).isocalendar()
        row = weeks.setdefault((f"{y}-W{w:02d}", a["type"]), {"week": f"{y}-W{w:02d}", "sport": a["type"], "count": 0, "hours": 0.0, "km": 0.0, "load": 0.0})
        row["count"] += 1
        row["hours"] += (a.get("duration") or 0) / 3600
        row["km"] += (a.get("distance") or 0) / 1000
        row["load"] += a.get("activityTrainingLoad") or 0
    return [{**r, "hours": round(r["hours"], 1), "km": round(r["km"], 1), "load": round(r["load"])} for _, r in sorted(weeks.items())]


@tool()
def get_training_trends(weeks: int = 12, end_date: str | None = None) -> list[dict]:
    """Weekly volume per sport (sessions, hours, km, training load) for the last N weeks."""
    end = date.fromisoformat(_day(end_date))
    acts = api().get_activities_by_date((end - timedelta(weeks=weeks)).isoformat(), end.isoformat())
    return weekly_trends([slim_activity(a) for a in acts])


@tool()
def get_readiness_today(day: str | None = None) -> dict:
    """One-shot morning check: Garmin training readiness, last night's sleep and HRV,
    resting HR and body battery."""
    g, d = api(), _day(day)
    return {
        "training_readiness": g.get_training_readiness(d),
        "sleep": g.get_sleep_data(d).get("dailySleepDTO"),
        "hrv": (g.get_hrv_data(d) or {}).get("hrvSummary"),
        "resting_hr": g.get_rhr_day(d),
        "body_battery": g.get_body_battery(d),
    }


# --- workouts (write) --------------------------------------------------------

SPORTS = {"running": 1, "cycling": 2, "strength_training": 5, "cardio_training": 6, "walking": 17, "hiking": 18}
STEP_TYPES = {"warmup": 1, "cooldown": 2, "interval": 3, "recovery": 4, "rest": 5}
TARGETS = {  # name -> (id, key, is_zone)
    "hr_zone": (4, "heart.rate.zone", True), "power_zone": (2, "power.zone", True),
    "hr": (4, "heart.rate.zone", False), "power": (2, "power.zone", False),
    "cadence": (3, "cadence", False), "pace": (6, "pace.zone", False),
}


def _pace_mps(p: str) -> float:
    """'4:30' (min/km) -> m/s."""
    m, s = p.split(":")
    return 1000 / (int(m) * 60 + int(s))


def _target(t: dict | None) -> dict:
    if not t:
        return {"targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}}
    if t["type"] not in TARGETS:
        raise ValueError(f"unknown target {t['type']!r}; use one of {list(TARGETS)}")
    tid, key, is_zone = TARGETS[t["type"]]
    out = {"targetType": {"workoutTargetTypeId": tid, "workoutTargetTypeKey": key}}
    if is_zone:
        return out | {"zoneNumber": int(t["zone"])}
    lo, hi = (_pace_mps(t["low"]), _pace_mps(t["high"])) if t["type"] == "pace" else (t["low"], t["high"])
    lo, hi = sorted((float(lo), float(hi)))  # Garmin wants slower pace / lower value first
    return out | {"targetValueOne": lo, "targetValueTwo": hi}


def build_workout(name: str, sport: str, steps: list[dict], description: str | None = None) -> dict:
    """Simple step list -> Garmin workout JSON. See push_workout_to_watch for the schema."""
    if sport not in SPORTS:
        raise ValueError(f"unknown sport {sport!r}; use one of {list(SPORTS)}")
    counter = iter(range(1, 10_000))

    def conv(s: dict) -> dict:
        n = next(counter)
        if s["type"] == "repeat":
            it = int(s["iterations"])
            return {"type": "RepeatGroupDTO", "stepOrder": n, "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat"},
                    "numberOfIterations": it, "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations"},
                    "endConditionValue": it, "workoutSteps": [conv(c) for c in s["steps"]]}
        if s["type"] not in STEP_TYPES:
            raise ValueError(f"unknown step type {s['type']!r}; use one of {list(STEP_TYPES) + ['repeat']}")
        if "duration_s" in s:
            end = ({"conditionTypeId": 2, "conditionTypeKey": "time"}, float(s["duration_s"]))
        elif "distance_m" in s:
            end = ({"conditionTypeId": 3, "conditionTypeKey": "distance"}, float(s["distance_m"]))
        else:
            end = ({"conditionTypeId": 1, "conditionTypeKey": "lap.button"}, None)
        return {"type": "ExecutableStepDTO", "stepOrder": n,
                "stepType": {"stepTypeId": STEP_TYPES[s["type"]], "stepTypeKey": s["type"]},
                "endCondition": end[0], "endConditionValue": end[1], "description": s.get("note"),
                **_target(s.get("target"))}

    def secs(s: dict) -> float:
        if s["type"] == "repeat":
            return int(s["iterations"]) * sum(secs(c) for c in s["steps"])
        return float(s.get("duration_s", 0))

    sport_type = {"sportTypeId": SPORTS[sport], "sportTypeKey": sport}
    return {"workoutName": name, "description": description, "sportType": sport_type,
            "estimatedDurationInSecs": int(sum(secs(s) for s in steps)),
            "workoutSegments": [{"segmentOrder": 1, "sportType": sport_type, "workoutSteps": [conv(s) for s in steps]}]}


@tool()
def garmin_list_workouts(limit: int = 50) -> list[dict]:
    """Workouts in your Garmin Connect library (id, name, sport, last updated)."""
    return [{"workoutId": w["workoutId"], "name": w.get("workoutName"), "sport": (w.get("sportType") or {}).get("sportTypeKey"),
             "updated": w.get("updatedDate")} for w in api().get_workouts(0, limit)]


@tool(ToolAnnotations(destructiveHint=False))
def push_workout_to_watch(name: str, sport: str, steps: list[dict], schedule_date: str | None = None,
                          description: str | None = None) -> dict:
    """Create a structured workout in Garmin Connect and optionally schedule it on a date
    (scheduled workouts sync to the watch on next sync).

    sport: running, cycling, strength_training, cardio_training, walking, hiking.
    steps: list of steps. A step is
      {"type": "warmup|interval|recovery|rest|cooldown",
       "duration_s": 600 | "distance_m": 1000 (omit both = until lap button),
       "target": {"type": "hr_zone|power_zone", "zone": 2}
               | {"type": "hr|power|cadence", "low": 140, "high": 150}
               | {"type": "pace", "low": "5:00", "high": "4:40"}   (min/km),
       "note": "optional text shown on watch"}
    or a repeat: {"type": "repeat", "iterations": 5, "steps": [...]}."""
    g = api()
    created = g.upload_workout(build_workout(name, sport, steps, description))
    out = {"workoutId": created["workoutId"], "name": name}
    if schedule_date:
        out["scheduled"] = g.schedule_workout(created["workoutId"], schedule_date)
    return out


@tool(ToolAnnotations(destructiveHint=True))
def update_workout_on_watch(workout_id: int, name: str, sport: str, steps: list[dict], description: str | None = None) -> dict:
    """Replace an existing workout's content (same schema as push_workout_to_watch); keeps its schedule."""
    return api().update_workout(workout_id, build_workout(name, sport, steps, description))


@tool(ToolAnnotations(destructiveHint=True))
def delete_workout_from_watch(workout_id: int) -> str:
    """Delete a workout from Garmin Connect (and its scheduled instances)."""
    api().delete_workout(workout_id)
    return f"deleted {workout_id}"


def login() -> None:
    g = Garmin(input("Garmin email: "), getpass.getpass("Password: "), prompt_mfa=lambda: input("MFA code: "))
    g.login(TOKENS)  # saves tokens to TOKENS (0600)
    print(f"Logged in. Tokens saved to {Path(TOKENS).expanduser()}")


def main() -> None:
    login() if sys.argv[1:] == ["login"] else mcp.run()


if __name__ == "__main__":
    main()
