from __future__ import annotations

import csv
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
import subprocess

from .models import AppState, EventLog, TestConfig
from .tapo_client import TapoController


class CycleService:
    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.base_dir = self.log_dir.parent
        self.state_path = self.base_dir / "runtime_state.json"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state = AppState()
        self._logs: list[EventLog] = []

    def _startup_script_path(self) -> Path:
        appdata = Path(os.getenv("APPDATA", ""))
        return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "tapo_p110m_cycle_tester_startup.cmd"

    def _install_startup_launcher(self) -> None:
        script_path = self._startup_script_path()
        script_path.parent.mkdir(parents=True, exist_ok=True)
        script = (
            "@echo off\n"
            "set NO_BROWSER=1\n"
            "set NO_RELOAD=1\n"
            "set AUTO_RESUME=1\n"
            f"cd /d \"{self.base_dir}\"\n"
            "call run.bat\n"
        )
        script_path.write_text(script, encoding="utf-8")

    def _remove_startup_launcher(self) -> None:
        script_path = self._startup_script_path()
        if script_path.exists():
            script_path.unlink()

    def _write_runtime_state(
        self,
        *,
        status: str,
        config: TestConfig,
        run_id: str,
        cycle: int,
        off_count: int,
        phase: str,
        phase_started_at: datetime | None = None,
    ) -> None:
        payload = {
            "version": 1,
            "status": status,
            "config": config.model_dump(),
            "run_id": run_id,
            "cycle": cycle,
            "off_count": off_count,
            "phase": phase,
            "phase_started_at": (phase_started_at or datetime.now()).isoformat(),
            "updated_at": datetime.now().isoformat(),
        }
        self.state_path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")

    def _read_runtime_state(self) -> dict | None:
        if not self.state_path.exists():
            return None
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def resume_if_needed(self) -> bool:
        state = self._read_runtime_state()
        if not state:
            return False
        if state.get("status") != "running":
            return False

        config_data = state.get("config", {})
        if config_data.get("mode") != "local":
            return False
        if not config_data.get("local_auto_resume", True):
            return False

        config = TestConfig(**config_data)
        self.start(config=config, run_id=state.get("run_id"), resume_state=state)
        return True

    def status(self) -> AppState:
        with self._lock:
            return self._state.model_copy(deep=True)

    def logs(self, limit: int = 500) -> list[EventLog]:
        with self._lock:
            return self._logs[-limit:]

    def start(self, config: TestConfig, run_id: str | None = None, resume_state: dict | None = None) -> AppState:
        with self._lock:
            if self._state.running:
                raise RuntimeError("Test is already running")

            run_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
            initial_cycle = int((resume_state or {}).get("cycle", 0))
            initial_off_count = int((resume_state or {}).get("off_count", 0))
            self._state = AppState(
                running=True,
                run_id=run_id,
                mode=config.mode,
                phase="starting",
                current_cycle=initial_cycle,
                cycle_count=config.cycle_count,
                off_count=initial_off_count,
                started_at=datetime.now(),
                last_error=None,
            )
            if resume_state is None:
                self._logs = []
            self._stop_event.clear()
            if config.mode == "local" and config.local_auto_startup:
                self._install_startup_launcher()
            self._write_runtime_state(
                status="running",
                config=config,
                run_id=run_id,
                cycle=initial_cycle,
                off_count=initial_off_count,
                phase="starting",
            )
            self._thread = threading.Thread(
                target=self._run,
                args=(config, run_id, resume_state),
                daemon=True,
                name="cycle-runner",
            )
            self._thread.start()
            return self._state.model_copy(deep=True)

    def stop(self) -> AppState:
        self._stop_event.set()
        with self._lock:
            self._state.phase = "stopping"
            return self._state.model_copy(deep=True)

    def _persist_progress(self, config: TestConfig, run_id: str, phase: str, cycle: int, off_count: int, phase_started_at: datetime | None = None) -> None:
        self._write_runtime_state(
            status="running",
            config=config,
            run_id=run_id,
            cycle=cycle,
            off_count=off_count,
            phase=phase,
            phase_started_at=phase_started_at,
        )

    def _emit(self, run_id: str, cycle: int, phase: str, event: str, off_count: int, result: str = "ok", detail: str | None = None) -> None:
        entry = EventLog(
            ts=datetime.now(),
            run_id=run_id,
            cycle=cycle,
            phase=phase,
            event=event,
            off_count=off_count,
            result=result,
            detail=detail,
        )
        log_path = self.log_dir / f"{run_id}.jsonl"
        with log_path.open("a", encoding="utf-8") as f:
            payload = entry.model_dump(mode="json")
            f.write(json.dumps(payload, ensure_ascii=True) + "\n")

        with self._lock:
            self._logs.append(entry)

    def _run_precheck(self, controller: TapoController, config: TestConfig, run_id: str, off_count: int) -> None:
        if not config.precheck_enabled:
            return
        self._emit(run_id, 0, "precheck", "precheck_start", off_count)
        for idx in range(1, config.precheck_probe_count + 1):
            state = controller.device_on(retries=config.command_retries)
            self._emit(run_id, 0, "precheck", "precheck_probe", off_count, detail=f"probe={idx},device_on={state}")
        self._emit(run_id, 0, "precheck", "precheck_pass", off_count)

    def _write_summary_csv(self, run_id: str, rows: list[dict], final_status: str) -> None:
        summary_path = self.log_dir / f"{run_id}_summary.csv"
        headers = [
            "run_id",
            "cycle",
            "result",
            "retry_extra_count",
            "off_latency_ms",
            "on_latency_ms",
            "cycle_duration_s",
            "off_count",
        ]
        with summary_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
            writer.writerow(
                {
                    "run_id": run_id,
                    "cycle": "FINAL",
                    "result": final_status,
                    "retry_extra_count": "",
                    "off_latency_ms": "",
                    "on_latency_ms": "",
                    "cycle_duration_s": "",
                    "off_count": "",
                }
            )

    def _wait_or_stop(self, seconds: int, run_id: str, cycle: int, phase: str, off_count: int) -> None:
        for remaining in range(seconds, 0, -1):
            if self._stop_event.is_set():
                raise RuntimeError("Stopped by user")
            with self._lock:
                self._state.countdown_total_s = seconds
                self._state.countdown_remaining_s = remaining
                self._state.phase_progress_pct = max(0.0, min(100.0, ((seconds - remaining) / seconds) * 100.0))
            if remaining == seconds or remaining % 10 == 0 or remaining == 1:
                self._emit(run_id, cycle, phase, "countdown", off_count, detail=f"remaining={remaining}s")
            time.sleep(1)

    def _wait_state(self, controller: TapoController, expected_on: bool, timeout_s: int, retries: int) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if controller.device_on(retries=retries) == expected_on:
                return
            time.sleep(0.5)
        raise RuntimeError(f"State verify timeout: expected_on={expected_on}")

    def _run(self, config: TestConfig, run_id: str, resume_state: dict | None = None) -> None:
        controller = TapoController(config.tapo_ip, config.tapo_email, config.tapo_password)
        cycle_summary_rows: list[dict] = []
        has_retry_cycle = False

        try:
            with self._lock:
                self._state.phase = "connecting"
                self._state.countdown_total_s = 0
                self._state.countdown_remaining_s = 0
                self._state.phase_progress_pct = 0.0
            self._persist_progress(config, run_id, "connecting", self._state.current_cycle, self._state.off_count)

            controller.connect()
            self._emit(run_id, 0, "init", "connected", 0)
            self._run_precheck(controller, config, run_id, off_count=0)

            controller.turn_on(retries=config.command_retries)
            if config.verify_state:
                self._wait_state(controller, expected_on=True, timeout_s=config.command_timeout_s, retries=config.command_retries)
            self._emit(run_id, 0, "init", "power_on_confirmed", 0)

            off_count = int((resume_state or {}).get("off_count", 0))
            resume_phase = (resume_state or {}).get("phase")
            resume_cycle = int((resume_state or {}).get("cycle", 0))
            next_cycle = max(1, resume_cycle if resume_cycle > 0 else 1)

            if resume_state and resume_phase == "off_wait" and resume_cycle > 0:
                off_wait_started_at = datetime.fromisoformat(resume_state.get("phase_started_at"))
                waited = (datetime.now() - off_wait_started_at).total_seconds()
                remaining_wait = max(0, int(config.off_duration_s - waited))
                if remaining_wait > 0:
                    with self._lock:
                        self._state.current_cycle = resume_cycle
                        self._state.phase = "off_wait"
                    self._wait_or_stop(remaining_wait, run_id, resume_cycle, "off_wait", off_count)

                with self._lock:
                    self._state.phase = "power_on"
                    self._state.current_cycle = resume_cycle
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0
                self._persist_progress(config, run_id, "power_on", resume_cycle, off_count)

                controller.turn_on(retries=config.command_retries)
                if config.verify_state:
                    self._wait_state(controller, expected_on=True, timeout_s=config.command_timeout_s, retries=config.command_retries)

                power_watt = controller.current_power_watt(retries=config.command_retries)
                detail = None if power_watt is None else f"power_w={power_watt:.2f}"
                self._emit(run_id, resume_cycle, "power_on", "turn_on_confirmed", off_count, detail=detail)
                self._emit(run_id, resume_cycle, "done", "cycle_pass", off_count)
                next_cycle = resume_cycle + 1

            for cycle in range(next_cycle, config.cycle_count + 1):
                if self._stop_event.is_set():
                    raise RuntimeError("Stopped by user")

                with self._lock:
                    self._state.current_cycle = cycle
                    self._state.phase = "on_countdown"
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0
                self._persist_progress(config, run_id, "on_countdown", cycle, off_count)

                self._emit(run_id, cycle, "on_countdown", "cycle_start", off_count)
                cycle_start = time.monotonic()
                self._wait_or_stop(config.on_duration_s, run_id, cycle, "on_countdown", off_count)

                retry_extra_count = 0

                if config.mode == "local" and config.local_shutdown_cmd:
                    self._emit(run_id, cycle, "power_off", "local_shutdown_triggered", off_count, detail=config.local_shutdown_cmd)
                    self._persist_progress(config, run_id, "power_off", cycle, off_count)
                    subprocess.Popen(config.local_shutdown_cmd, shell=True)

                with self._lock:
                    self._state.phase = "power_off"
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0
                self._persist_progress(config, run_id, "power_off", cycle, off_count)

                off_t0 = time.monotonic()
                off_attempts = controller.turn_off(retries=config.command_retries)
                retry_extra_count += max(0, off_attempts - 1)
                if config.verify_state:
                    self._wait_state(controller, expected_on=False, timeout_s=config.command_timeout_s, retries=config.command_retries)
                off_latency_ms = int((time.monotonic() - off_t0) * 1000)
                off_count += 1
                self._emit(run_id, cycle, "power_off", "turn_off_confirmed", off_count, detail=f"off_latency_ms={off_latency_ms},attempts={off_attempts}")

                with self._lock:
                    self._state.off_count = off_count
                    self._state.phase = "off_wait"
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0
                self._persist_progress(config, run_id, "off_wait", cycle, off_count, phase_started_at=datetime.now())

                self._wait_or_stop(config.off_duration_s, run_id, cycle, "off_wait", off_count)

                with self._lock:
                    self._state.phase = "power_on"
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0
                self._persist_progress(config, run_id, "power_on", cycle, off_count)

                on_t0 = time.monotonic()
                on_attempts = controller.turn_on(retries=config.command_retries)
                retry_extra_count += max(0, on_attempts - 1)
                if config.verify_state:
                    self._wait_state(controller, expected_on=True, timeout_s=config.command_timeout_s, retries=config.command_retries)
                on_latency_ms = int((time.monotonic() - on_t0) * 1000)

                power_watt = controller.current_power_watt(retries=config.command_retries)
                detail = f"on_latency_ms={on_latency_ms},attempts={on_attempts}"
                if power_watt is not None:
                    detail = f"{detail},power_w={power_watt:.2f}"
                self._emit(run_id, cycle, "power_on", "turn_on_confirmed", off_count, detail=detail)

                cycle_duration_s = round(time.monotonic() - cycle_start, 3)
                cycle_result = "pass_with_retry" if retry_extra_count > 0 else "pass"
                if retry_extra_count > 0:
                    has_retry_cycle = True
                self._emit(
                    run_id,
                    cycle,
                    "done",
                    "cycle_pass",
                    off_count,
                    result=cycle_result,
                    detail=f"retry_extra={retry_extra_count},off_latency_ms={off_latency_ms},on_latency_ms={on_latency_ms},cycle_duration_s={cycle_duration_s}",
                )
                cycle_summary_rows.append(
                    {
                        "run_id": run_id,
                        "cycle": cycle,
                        "result": cycle_result,
                        "retry_extra_count": retry_extra_count,
                        "off_latency_ms": off_latency_ms,
                        "on_latency_ms": on_latency_ms,
                        "cycle_duration_s": cycle_duration_s,
                        "off_count": off_count,
                    }
                )

            with self._lock:
                self._state.phase = "completed"
                self._state.running = False
                self._state.ended_at = datetime.now()
                self._state.last_error = None
                self._state.countdown_total_s = 0
                self._state.countdown_remaining_s = 0
                self._state.phase_progress_pct = 100.0

            self._write_runtime_state(
                status="completed",
                config=config,
                run_id=run_id,
                cycle=config.cycle_count,
                off_count=off_count,
                phase="completed",
            )
            if config.mode == "local" and config.local_auto_startup:
                self._remove_startup_launcher()

            final_event = "run_pass_with_retry" if has_retry_cycle else "run_pass"
            self._emit(run_id, 0, "completed", final_event, off_count)
            if config.summary_csv:
                self._write_summary_csv(run_id, cycle_summary_rows, final_event)

        except Exception as exc:
            if str(exc) == "Stopped by user":
                with self._lock:
                    self._state.phase = "stopped"
                    self._state.running = False
                    self._state.ended_at = datetime.now()
                    self._state.last_error = None
                    self._state.countdown_total_s = 0
                    self._state.countdown_remaining_s = 0
                    self._state.phase_progress_pct = 0.0

                self._write_runtime_state(
                    status="stopped",
                    config=config,
                    run_id=run_id,
                    cycle=self._state.current_cycle,
                    off_count=self._state.off_count,
                    phase="stopped",
                )
                if config.mode == "local" and config.local_auto_startup:
                    self._remove_startup_launcher()
                self._emit(run_id, self._state.current_cycle, "stopped", "run_stopped", self._state.off_count)
                if config.summary_csv:
                    self._write_summary_csv(run_id, cycle_summary_rows, "run_stopped")
                return

            with self._lock:
                self._state.phase = "error"
                self._state.running = False
                self._state.ended_at = datetime.now()
                self._state.last_error = str(exc)
                self._state.countdown_total_s = 0
                self._state.countdown_remaining_s = 0
                self._state.phase_progress_pct = 0.0

            self._write_runtime_state(
                status="failed",
                config=config,
                run_id=run_id,
                cycle=self._state.current_cycle,
                off_count=self._state.off_count,
                phase="error",
            )
            if config.mode == "local" and config.local_auto_startup:
                self._remove_startup_launcher()

            self._emit(run_id, self._state.current_cycle, "error", "run_fail", self._state.off_count, result="fail", detail=str(exc))
            if config.summary_csv:
                self._write_summary_csv(run_id, cycle_summary_rows, "run_fail")
        finally:
            controller.disconnect()
