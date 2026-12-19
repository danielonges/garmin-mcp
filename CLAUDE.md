# CLAUDE.md

Personal Garmin Connect MCP server (stdio, Python 3.12+, managed with `uv`). See README.md for setup and the tool list.

## Layout

- `src/garmin_mcp/server.py`: the whole server. Sections: activities, sleep/recovery/wellness, Garmin training metrics, computed cross-tool metrics (PMC, trends, readiness), workouts (write), then `login()` / `main()`.
- `src/garmin_mcp/__init__.py` re-exports `main`; `__main__.py` enables `python -m garmin_mcp`.
- `tests/test_server.py`: offline pytest checks for the pure logic.
- `pyproject.toml`: hatchling build, entry point `garmin-mcp = garmin_mcp:main`. Deps: `garminconnect`, `mcp`; dev group: `pytest`.

## Commands

```sh
uv sync
uv run pytest                        # must pass before any commit
uv run garmin-mcp login              # interactive, needs a real account; do not run unprompted
uv run garmin-mcp                    # starts the stdio server
```

## Conventions

- Register tools with the local `@tool()` decorator, not `mcp.tool` directly. It converts exceptions into `ToolError` so the model sees the message; the SDK hides everything else.
- Tools are read-only by default (`READ` annotation). Anything that writes to Garmin passes `ToolAnnotations(destructiveHint=...)` explicitly: `False` for create, `True` for update and delete.
- Keep tool bodies thin. Put logic worth testing in a pure function (`pmc`, `load_flag`, `build_workout`, `slim_weather`, `streams`, `weekly_trends`) and test that offline. Tool functions themselves are not unit-tested because they need a live account.
- Tool docstrings are the model-facing description. Write them for the model: units, defaults, ranges, what `{}` means.
- No caching. Every call is live; do not add a cache layer unless asked.
- Garmin calls go through `api()`, which logs in lazily once from saved tokens.
- Deliberate shortcuts carry a `# ponytail:` comment naming the ceiling. Leave them in place; add one when you take a new shortcut.
- Style: dense, no abstractions for single use, match the existing formatting. New dependencies need a reason.

## Pitfalls

- Never commit credentials or tokens. Tokens live in `~/.garminconnect`, outside the repo; `.gitignore` covers `.venv/` and `__pycache__/`.
- `garminconnect` wraps an unofficial API, so response shapes can change without notice. Read fields with `.get()` and expect nulls.
- Garmin returns temperatures in °F and the tools convert to °C. Wind speed is left in Garmin's raw unit.
- Training load is Garmin's EPOC-based value, not TSS. Don't label PMC output as TSS.
- Date-range tools cap at 31 days (`_days`) to avoid 429s; PMC uses a 180-day warm-up fetch.
- Workout paces are `"m:ss"` min/km strings; `_target` converts them to m/s and orders low/high as Garmin expects.
