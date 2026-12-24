# AGENTS.md

Local internet speed tracker: a scheduled collector writes SQLite rows, and a
stdlib HTTP server renders them. No third-party Python packages, no JS build
step, no CDN assets. Keep it that way unless there is a strong reason; the
NixOS module runs the code under a bare `pkgs.python3`.

## Commands

```sh
python3 -m unittest discover -s tests -v   # test suite
python3 collector/run_test.py              # one measurement; exit 1 on failure
python3 webapp/app.py                      # serve on 0.0.0.0:8765
python3 -m py_compile speedtracker/*.py collector/*.py webapp/*.py
node --check webapp/static/app.js          # if node is available
```

`run_test.py` requires an external `librespeed-cli`, `speedtest` (Ookla), or
`speedtest-cli` on PATH; the repo does not vendor one. For tests or local
experiments, a fake `librespeed-cli` script that prints the expected JSON works
(the collector shells out to the CLI).

## Architecture

- `speedtracker/speedtest.py`: provider detection, subprocess invocation, JSON
  normalization. Ookla reports bandwidth in bytes/s, `speedtest-cli` in bits/s,
  and LibreSpeed's `--json` already reports Mbps. All are normalized to Mbps.
  `detect_provider()` prefers `librespeed-cli`, then `speedtest`, then
  `speedtest-cli`.
- `speedtracker/db.py`: connection pragmas, schema/migrations, queries,
  range parsing, auto-bucketing. Shared by both executables via
  `sys.path.insert(ROOT)`.
- `collector/run_test.py`: takes an `flock` on the DB directory, runs the test,
  always records a row (failed runs get `ok=0` with `error`), exits non-zero on
  failure so systemd marks the unit failed.
- `webapp/app.py`: `ThreadingHTTPServer` serving `/`, `/static/*`, and the
  `/api/*` endpoints. The UI is plain HTML + hand-drawn SVG in
  `webapp/static/app.js`.

Control flow: systemd timer -> collector -> `speed.db` (WAL) <- webapp -> browser.
The webapp auto-buckets server-side to ~400 points; the browser never receives
the whole history for long ranges.

## Non-obvious rules

- **Timestamps are UTC strings `YYYY-MM-DDTHH:MM:SSZ`.** Lexical ordering and
  SQLite `strftime` both depend on this exact format. The UI converts to local
  time; do not store local time.
- **Migrations**: bump `SCHEMA_VERSION` in `speedtracker/db.py` and add an
  `if version < N:` block in `init_db()`. It runs on every collector and web
  server start, so migrations must be idempotent and safe under concurrent
  startup.
- **Failed measurements are data, not errors.** Charts filter `ok=1`; the API
  `meta.last_failure` and the UI banner surface failures. Don't skip recording
  a failure.
- **Aggregated queries average within buckets and exclude failures.** Raw
  queries also exclude failures.
- **Changing the collector/provider output format** means updating both the
  parser and `tests/test_speedtest.py`.
- **LibreSpeed is the default provider.** `LIBRESPEED_SERVER` holds
  comma-separated server IDs passed as `--server`; telemetry/sharing is opt-in
  in the CLI and the collector never enables it. Other providers are selected
  with `SPEEDTEST_PROVIDER`.
- **The NixOS module copies the repo into the Nix store at evaluation time.**
  Editing source requires `nixos-rebuild switch`; manual `python3` runs read the
  working tree. The default package only copies `speedtracker/`, `collector/`,
  and `webapp/`.
- **Service state lives in `/var/lib/speedtracker/speed.db`** (systemd
  `StateDirectory`) under the `speedtracker` user. `data/speed.db` is only the
  ad-hoc default when running manually.
- **The webapp has no authentication** and binds `0.0.0.0` for LAN access. The
  NixOS module opens the firewall port. Set `SPEEDTRACKER_HOST=127.0.0.1` to
  restrict it.
- **Keep the frontend dependency-free.** `webapp/static/app.js` renders SVG
  directly; there is no bundler and no npm.

## API behavior worth knowing

- `/api/measurements?range=...` accepts `6h`, `24h`, `7d`, `30d`, `all`, or
  `Ns/Nm/Nh/Nd/Nw`; invalid ranges return 400.
- Without `bucket`, `auto_bucket()` picks a nice size (60s..1w) targeting ~400
  points; short spans return raw rows.
- `from`/`to` must be exact `YYYY-MM-DDTHH:MM:SSZ`. If only `to` is given, the
  range is computed backwards from `to`.
- `/api/latest` returns `{last_ok, last_failure, total, first_ts}`.

## Testing notes

Tests use only `unittest` and temporary SQLite files. The collector/API are not
covered by unit tests; after touching them, run the fake-CLI collector path and
curl the endpoints (see README) to verify end-to-end.
