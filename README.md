# Internet Speed Tracker

Runs a speed test on a schedule, records every result in SQLite, and serves a
small local web app with charts of the history. It is all Python standard
library (no pip dependencies, no CDN assets), so it works on a bare NixOS
`python3`.

```
systemd timer ──▶ collector/run_test.py ──▶ data/speed.db ◀── webapp/app.py ──▶ browser
```

## Layout

```
collector/run_test.py     one measurement per invocation; records failures too
speedtracker/speedtest.py runs and normalizes Ookla / speedtest-cli output
speedtracker/db.py        schema, migrations, queries, time bucketing
webapp/app.py             HTTP server: chart page + JSON API
webapp/static/            HTML/CSS/JS, hand-drawn SVG charts, no dependencies
nixos/speedtracker.nix    NixOS module: systemd timer, web service, service user
tests/                    unittest suite
```

## Running manually

Install a speed test CLI first (this project does not vendor one):

```sh
# choose one
nix-shell -p speedtest-cli --run 'speedtest-cli --version'
nix-shell -p ookla-speedtest --run 'speedtest --version'
```

Then:

```sh
python3 collector/run_test.py          # records one measurement (exit 1 on failure)
python3 webapp/app.py                  # http://localhost:8765/
python3 -m unittest discover -s tests -v
```

Configuration is via environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `SPEEDTRACKER_DB` | `<repo>/data/speed.db` | SQLite file |
| `SPEEDTEST_PROVIDER` | `auto` | `auto`, `ookla`, or `speedtest-cli` |
| `SPEEDTEST_TIMEOUT` | `120` | seconds before a run is recorded as failed |
| `SPEEDTRACKER_HOST` | `0.0.0.0` | bind address; use `127.0.0.1` to keep it local |
| `SPEEDTRACKER_PORT` | `8765` | web port |

`auto` prefers `speedtest` (Ookla) over `speedtest-cli` when both are on PATH.

## NixOS setup

Import the module from your `configuration.nix` using the absolute path to this
repository:

```nix
{
  imports = [
    /home/myshy_agent/projects/internet_speed_tracker/nixos/speedtracker.nix
  ];

  services.speedtracker = {
    enable = true;
    # port = 8765;
    # interval = "30min";
    # openFirewall = true;
    # speedtestProvider = "auto";

    # The Python speedtest-cli is unmaintained and often fails to find
    # servers. The official client is usually more reliable:
    # speedtestPackage = pkgs.ookla-speedtest;
  };
}
```

The module:

- creates a `speedtracker` system user and `/var/lib/speedtracker/speed.db`
- runs the collector 2 minutes after boot, then every `interval`
- runs the web app as a normal service on `0.0.0.0:<port>`
- opens `<port>` in the firewall when `openFirewall` is true

The default `package` copies the repo into the Nix store, so **run
`nixos-rebuild switch` after changing the code**. Override `services.speedtracker.package`
if you package it yourself.

Useful commands:

```sh
systemctl status speedtracker-web
systemctl start speedtracker-collector      # test immediately
journalctl -u speedtracker-collector -f
systemctl list-timers 'speedtracker-*'
```

## Viewing from another machine

Because the web app binds `0.0.0.0` and the module opens the firewall port, any
machine on the same LAN can reach it. Find this PC's address and open:

```
http://<pc-lan-ip>:8765/
```

`ip -4 addr` (or `hostname -I`) prints the address. If mDNS is enabled on the
network, `http://<hostname>.local:8765/` may work too (NixOS: `services.avahi.enable = true;`
plus the `nssmdns4` option for your nixpkgs version).

There is no authentication. Keep the port on the LAN, or set
`SPEEDTRACKER_HOST=127.0.0.1` if you only need local access.

## API

| Endpoint | Description |
|---|---|
| `GET /api/measurements?range=24h` | successful samples, auto-bucketed |
| `GET /api/measurements?from=...&to=...` | explicit ISO-8601 UTC bounds |
| `GET /api/measurements?range=all&bucket=3600` | force a bucket in seconds |
| `GET /api/latest` | last success, last failure, total, first timestamp |
| `GET /api/health` | `{"ok": true}` |

`range` accepts `6h`, `24h`, `7d`, `30d`, `all`, or any `Ns`/`Nm`/`Nh`/`Nd`/`Nw`.
When `bucket` is omitted, the server picks a bucket that yields roughly 400
points; short ranges are returned raw.

## Data model

```sql
measurements(
  id INTEGER PRIMARY KEY,
  ts TEXT,              -- UTC, "YYYY-MM-DDTHH:MM:SSZ"
  download_mbps REAL, upload_mbps REAL,
  latency_ms REAL, jitter_ms REAL,
  server TEXT, ok INTEGER, error TEXT
)
```

- Failed runs are stored with `ok=0` and an `error`; the chart ignores them but
  the UI shows a banner when the newest run failed.
- Timestamps are UTC ISO strings, chosen so lexical ordering and SQLite
  `strftime` both work. The UI renders them in the browser's local time.
- SQLite runs in WAL mode so the web server can read while the collector writes.

## Gotchas

- **Speed tests are noisy.** Results depend on the selected server; the server
  name is stored with each sample. Don't compare samples across servers blindly.
- **Overlapping runs are prevented** by an `flock` on the DB directory; a
  skipped run exits 0. The timer does not queue runs.
- **The collector exits non-zero on failure** even though it records the failed
  row, so systemd marks the unit failed. That is intentional; the timer keeps
  going.
- **No retention policy is implemented.** Delete old rows yourself if needed
  (`DELETE FROM measurements WHERE ts < ...`), then `VACUUM`.
- **Schema migrations**: bump `SCHEMA_VERSION` in `speedtracker/db.py` and add
  a `if version < N:` block to `init_db()`. It runs on every service start.
- **Default Nix package is snapshotted** at rebuild time (see above), unlike
  the manual `python3` invocation which reads the working tree live.
- The frontend draws its own SVG charts and has no CDN dependency, so the page
  still renders when the internet itself is down.
