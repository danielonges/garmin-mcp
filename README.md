# garmin-mcp

Personal MCP server for Garmin Connect. It covers the Garmin features of athletedata, runs on your machine and needs no subscription.

## Setup

```sh
uv sync
uv run garmin-mcp login          # asks for your email, password and MFA code once; saves tokens to ~/.garminconnect (0600)
claude mcp add garmin -- uv --directory "$PWD" run garmin-mcp
```

Claude Desktop: add `{"command": "uv", "args": ["--directory", "/abs/path/garmin-mcp", "run", "garmin-mcp"]}` under `mcpServers.garmin`.

Environment variables: `GARMINTOKENS` sets the token location. `GARMIN_DOWNLOADS` sets where activity files are saved (default `~/garmin-activities`).

## Tools

| athletedata | here |
|---|---|
| garmin_get_activities / _activity / _activity_details | same names; details returns laps and time-series streams |
| garmin_list_activity_files / _get_activity_file | `garmin_download_activity_file` (FIT/TCX/GPX/CSV to disk) |
| sleep, hrv, heart_rate, stress, respiration, pulse_ox | same names; sleep and hrv accept ranges of up to 31 days |
| body_composition, daily_summaries, user_metrics, health_snapshot, move_iq | same names |
| get_readiness_today | same; built from Garmin's Training Readiness, sleep, HRV, RHR and Body Battery |
| get_pmc_status + get_load_flag + get_injury_risk | `get_pmc_status`: CTL/ATL/TSB, 7-day ramp and ACWR flag, computed from Garmin training load |
| get_load_balance | `garmin_get_training_status` (Garmin's own 4-week load balance and ACWR) |
| get_power_curve / get_pace_curve | `garmin_get_power_curve` / `garmin_get_pace_curve` (fastest splits) |
| get_training_trends | same; weekly sessions, hours, km and load per sport |
| push / update / delete_workout_from_watch | same names, plus `garmin_list_workouts` |
| extra | `garmin_get_training_readiness`, `garmin_get_body_battery`, `garmin_get_personal_records` |
| extra | `garmin_get_activity_weather`: nearest weather station's reading at the run's start (°C, humidity, wind, conditions, station distance); `{}` for indoor runs. Use it instead of the watch's temperature, which reads hot from body heat |

Not included: skin temperature (garminconnect has no endpoint for it), `garmin_refetch_day` (there is no cache, so every call is live), swim workouts (they need pool length and stroke data), and athletedata's non-Garmin sources.

## Caveats

- This uses Garmin's unofficial web API through `garminconnect`, not the official Health API, which only approved businesses can use. Garmin changed its login flow in March 2026, and a change like that can break logins again. If that happens, run `uv lock --upgrade-package garminconnect`.
- Pulling long ranges quickly can hit HTTP 429 rate limits.
- PMC load is Garmin's EPOC-based training load, not TSS. Compare trends over time; don't compare absolute values with TrainingPeaks or intervals.icu numbers.

Test: `uv run python test_garmin_mcp.py` (runs offline).
