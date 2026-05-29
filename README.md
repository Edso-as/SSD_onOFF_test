# Tapo P110M Cycle Tester

Browser-based hardware cycle tester for TP-Link Tapo P110M.

## Features

- Adjustable flow: power on -> countdown -> power off -> wait -> power on
- Two modes: `local` and `remote`
- Configurable cycle count and timing
- Auto-stop when exception occurs
- Event logs with `off_count` verification per cycle
- Pre-check gate before run starts
- Per-cycle latency metrics: `off_latency_ms` and `on_latency_ms`
- `PASS_WITH_RETRY` grading when a cycle succeeds with retries
- Auto-generated summary CSV report
- Credentials loaded from `config/tapo_credentials.txt` (no password shown in GUI)
- GUI countdown and progress bar
- One-click export of latest report (`/api/report/latest`)
- Browser dashboard for control and monitoring

## Default Test Flow

- `cycle_count`: 5
- `on_duration_s`: 180
- `off_duration_s`: 20

## Setup

1. Create or activate your Python environment.
2. Install dependencies:
   - `pip install -r requirements.txt`
3. Create credential file:
   - Copy `config/tapo_credentials.txt.example` to `config/tapo_credentials.txt`
   - Fill file with:
     - `email=your_tapo_email`
     - `password=your_tapo_password`
4. Run app:
   - `python -m uvicorn app.main:app --host 0.0.0.0 --port 8711 --reload`
5. Open browser:
   - `http://127.0.0.1:8711`

## Security Notes

- `runtime_state.json` stores runtime config (including credentials), do not share it.
- Rotate Tapo account password periodically.

## Mode Behavior

- `remote`: only control Tapo plug from this app.
- `local`: same as remote, and optionally run `local_shutdown_cmd` before turn-off command.

## Log Format

Logs are saved to `logs/<run_id>.jsonl`.

Each line includes:

- `ts`
- `run_id`
- `cycle`
- `phase`
- `event`
- `off_count`
- `result`
- `detail`

## Summary Report

- Output file: `logs/<run_id>_summary.csv`
- Core fields: `cycle`, `result`, `retry_extra_count`, `off_latency_ms`, `on_latency_ms`, `cycle_duration_s`
- Download endpoint: `GET /api/report/latest`

## Pass Criteria

- All cycles complete without `run_fail`
- Each cycle has `turn_off_confirmed`
- `off_count` should equal cycle index at each power-off step
