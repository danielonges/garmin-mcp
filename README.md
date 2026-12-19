# garmin-mcp

A personal [MCP](https://modelcontextprotocol.io) server for Garmin Connect. It runs locally over stdio and gives an MCP client (Claude Code, Claude Desktop) live access to your activities, sleep, HRV, recovery and training metrics. It can also push structured workouts to your watch. No subscription and no cache: every call hits Garmin.

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- A Garmin Connect account

## Setup

```sh
uv sync
uv run garmin-mcp login          # asks for your email, password and MFA code once; saves tokens to ~/.garminconnect (0600)
claude mcp add garmin -- uv --directory "$PWD" run garmin-mcp
```

Claude Desktop: add `{"command": "uv", "args": ["--directory", "/abs/path/garmin-mcp", "run", "garmin-mcp"]}` under `mcpServers.garmin`.

The server never sees your password. Only `login` does, and it stores tokens, not credentials. If the tokens expire, tool calls fail with "Run `garmin-mcp login` in a terminal"; run it again.

| Environment variable | Default | Purpose |
|---|---|---|
| `GARMINTOKENS` | `~/.garminconnect` | Where login tokens are stored |
| `GARMIN_DOWNLOADS` | `~/garmin-activities` | Where `garmin_download_activity_file` saves files |

## Tools

All tools are read-only except the three workout tools, which write to Garmin Connect. Dates are `YYYY-MM-DD` and default to today.

**Activities**
- `garmin_get_activities`: list by date range and optional type, with key metrics
- `garmin_get_activity`: full summary of one activity
- `garmin_get_activity_details`: laps plus time-series streams (HR, pace, power, cadence, elevation), downsampled
- `garmin_download_activity_file`: save FIT/TCX/GPX/KML/CSV to disk
- `garmin_get_activity_weather`: nearest weather station's reading at the activity's start (°C, humidity, wind, conditions, station distance); `{}` for indoor activities. Prefer it to the watch's temperature, which reads hot from body heat

**Sleep, recovery and wellness**
- `garmin_get_sleep`, `garmin_get_hrv`: accept ranges of up to 31 days
- `garmin_get_heart_rate`, `garmin_get_stress`, `garmin_get_respiration`, `garmin_get_pulse_ox`, `garmin_get_body_battery`
- `garmin_get_body_composition`, `garmin_get_daily_summaries`, `garmin_get_user_metrics` (VO2max, fitness age, race predictions, lactate threshold), `garmin_get_health_snapshot`, `garmin_get_move_iq`

**Training metrics**
- `garmin_get_training_readiness`, `garmin_get_training_status` (Garmin's own acute:chronic load and 4-week load balance)
- `garmin_get_power_curve`, `garmin_get_pace_curve` (fastest splits), `garmin_get_personal_records`
- `get_readiness_today`: morning check combining readiness, sleep, HRV, resting HR and body battery
- `get_pmc_status`: CTL/ATL/TSB, 7-day ramp and an ACWR flag, computed from Garmin training load
- `get_training_trends`: weekly sessions, hours, km and load per sport

**Workouts (write)**
- `garmin_list_workouts`
- `push_workout_to_watch`: create a structured workout (warm-up, intervals, repeats, HR/power/pace/cadence targets) and optionally schedule it; it syncs to the watch on the next sync
- `update_workout_on_watch`, `delete_workout_from_watch`

The `push_workout_to_watch` docstring documents the step schema.

Not included: skin temperature (`garminconnect` has no endpoint), swim workouts (they need pool length and stroke data), and non-Garmin data sources.

## Caveats

- This uses Garmin's unofficial web API through [`garminconnect`](https://github.com/cyberjunky/python-garminconnect), not the official Health API, which only approved businesses can use. Garmin changed its login flow in March 2026, and a change like that can break logins again. If that happens, run `uv lock --upgrade-package garminconnect`.
- Pulling long ranges quickly can hit HTTP 429 rate limits.
- PMC load is Garmin's EPOC-based training load, not TSS. Compare trends over time; don't compare absolute values with TrainingPeaks or intervals.icu numbers.
- `garmin_get_activity_weather` returns wind speed in Garmin's raw unit, likely mph.

## Development

The server lives in `src/garmin_mcp/server.py`. Tests are offline and cover the computed logic (PMC, load flag, workout builder, stream and weather shaping) and tool registration:

```sh
uv sync
uv run pytest
```

Tools that call Garmin are not covered, since that needs a live account.

## License

[MIT](LICENSE)
