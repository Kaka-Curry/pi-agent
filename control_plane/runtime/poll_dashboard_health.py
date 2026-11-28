#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'control_plane' / 'runtime'
META_FILE = RUNTIME / 'polaris_dashboard.json'
HEALTH_FILE = RUNTIME / 'polaris_dashboard.health.json'
WATCH_PID_FILE = RUNTIME / 'poll_dashboard_health.pid'
WATCH_LOG_FILE = RUNTIME / 'poll_dashboard_health.log'
DASHBOARD_SCRIPT = RUNTIME / 'polaris_dashboard.py'
DASHBOARD_STDOUT_LOG = RUNTIME / 'polaris_dashboard.log'


def log_event(message: str) -> None:
    line = f'[{now_iso()}] {message}\n'
    with WATCH_LOG_FILE.open('a', encoding='utf-8') as fh:
        fh.write(line)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def tail_file(path: Path, max_lines: int = 20) -> str:
    if not path.exists():
        return ''
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except Exception as exc:
        return f'<failed to read {path.name}: {exc}>'
    if not lines:
        return ''
    return '\n'.join(lines[-max_lines:])


def log_exception(prefix: str, exc: BaseException) -> None:
    stack = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log_event(f'{prefix}: {exc}\n{stack.rstrip()}')


def process_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception as exc:
        return {'_error': f'{path.name} parse failed: {exc}'}


def read_metadata() -> dict:
    return read_json(META_FILE)


def fetch_status(url: str, timeout: float) -> tuple[bool, dict | None, str | None, int | None]:
    api_url = url.rstrip('/') + '/api/status'
    req = urllib.request.Request(api_url, headers={'Cache-Control': 'no-store'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, 'status', None) or resp.getcode()
            body = resp.read().decode('utf-8')
            data = json.loads(body)
            return True, data, None, code
    except urllib.error.HTTPError as exc:
        return False, None, f'http error: {exc}', exc.code
    except urllib.error.URLError as exc:
        return False, None, f'url error: {exc}', None
    except Exception as exc:
        return False, None, f'fetch failed: {exc}', None


def derive_health(meta: dict, payload: dict | None, fetch_ok: bool, fetch_error: str | None, http_code: int | None) -> dict:
    pid = meta.get('pid')
    url = meta.get('url')
    pid_alive = process_alive(pid if isinstance(pid, int) else None)

    state = 'missing-meta'
    if meta and not meta.get('_error'):
        state = 'degraded'
        if pid_alive and fetch_ok:
            state = 'healthy'
        elif not pid_alive:
            state = 'dead-pid'
        elif fetch_error:
            state = 'http-failed'

    payload = payload or {}
    consistency = payload.get('consistency') or {}
    severity_counts = consistency.get('severity_counts') or {}
    anomalies = consistency.get('anomalies') or []

    return {
        'checked_at': now_iso(),
        'state': state,
        'meta_present': bool(meta),
        'meta_error': meta.get('_error') if meta else None,
        'pid': pid,
        'pid_alive': pid_alive,
        'url': url,
        'http_ok': fetch_ok,
        'http_code': http_code,
        'http_error': fetch_error,
        'dashboard_generated_at': payload.get('generated_at'),
        'live_state': payload.get('live_state'),
        'progress_summary': payload.get('progress_summary'),
        'anomaly_count': len(anomalies),
        'severity_counts': severity_counts,
        'metadata_started_at': meta.get('started_at') if meta else None,
        'metadata_host': meta.get('host') if meta else None,
        'metadata_port': meta.get('port') if meta else None,
    }


def write_health(health: dict) -> None:
    HEALTH_FILE.write_text(json.dumps(health, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def spawn_dashboard_if_needed(timeout: float) -> str | None:
    try:
        meta = read_metadata()
        pid = meta.get('pid') if isinstance(meta, dict) else None
        if isinstance(pid, int) and process_alive(pid):
            log_event(f'auto-start skipped: dashboard already alive pid={pid}')
            return None
        if not DASHBOARD_SCRIPT.exists():
            error = f'missing dashboard script: {DASHBOARD_SCRIPT}'
            log_event(f'auto-start failed: {error}')
            return error

        log_event(f'auto-start attempt: launching {DASHBOARD_SCRIPT.name}')
        with DASHBOARD_STDOUT_LOG.open('a', encoding='utf-8') as logf:
            proc = subprocess.Popen(
                [sys.executable, str(DASHBOARD_SCRIPT)],
                cwd=str(ROOT),
                stdout=logf,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        log_event(f'auto-start spawned pid={proc.pid}')

        deadline = time.time() + max(timeout, 1.0)
        while time.time() < deadline:
            meta = read_metadata()
            pid = meta.get('pid') if isinstance(meta, dict) else None
            url = meta.get('url') if isinstance(meta, dict) else None
            if isinstance(pid, int) and process_alive(pid) and url:
                log_event(f'auto-start success: dashboard pid={pid} url={url}')
                return None
            if proc.poll() is not None:
                tail = tail_file(DASHBOARD_STDOUT_LOG)
                error = f'dashboard process exited rc={proc.returncode}'
                if tail:
                    error = f'{error}; child log tail:\n{tail}'
                log_event(f'auto-start failed: {error}')
                return error
            time.sleep(0.2)

        tail = tail_file(DASHBOARD_STDOUT_LOG)
        error = 'dashboard auto-start timed out waiting for metadata'
        if tail:
            error = f'{error}; child log tail:\n{tail}'
        log_event(f'auto-start failed: {error}')
        return error
    except Exception as exc:
        log_exception('auto-start exception', exc)
        return f'auto-start exception: {exc}'


def run_once(timeout: float, auto_start: bool = False, startup_timeout: float = 5.0) -> int:
    startup_error = None
    if auto_start:
        startup_error = spawn_dashboard_if_needed(startup_timeout)

    meta = read_metadata()
    url = meta.get('url') if isinstance(meta, dict) else None
    if not url:
        error = startup_error or 'missing url in metadata'
        health = derive_health(meta if isinstance(meta, dict) else {}, None, False, error, None)
        health['auto_start'] = {'enabled': auto_start, 'error': startup_error}
        write_health(health)
        return 1

    ok, payload, err, code = fetch_status(url, timeout)
    health = derive_health(meta, payload, ok, err, code)
    health['auto_start'] = {'enabled': auto_start, 'error': startup_error}
    write_health(health)
    return 0 if health.get('state') == 'healthy' else 1


def watch_loop(interval: float, timeout: float, auto_start: bool, startup_timeout: float) -> int:
    stop = False

    def _stop(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    last_rc = 0
    while not stop:
        try:
            last_rc = run_once(timeout, auto_start=auto_start, startup_timeout=startup_timeout)
        except Exception as exc:
            log_exception('watch-loop exception', exc)
            last_rc = 1
        time.sleep(max(interval, 0.2))
    return last_rc


def start_daemon(args: argparse.Namespace) -> int:
    if WATCH_PID_FILE.exists():
        try:
            existing_pid = int(WATCH_PID_FILE.read_text(encoding='utf-8').strip())
        except Exception:
            existing_pid = None
        if existing_pid and process_alive(existing_pid):
            print(f'poll_dashboard_health already running with pid {existing_pid}')
            return 0
        WATCH_PID_FILE.unlink(missing_ok=True)

    with WATCH_LOG_FILE.open('a', encoding='utf-8') as logf:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__)),
                '--watch',
                '--interval',
                str(args.interval),
                '--timeout',
                str(args.timeout),
                '--startup-timeout',
                str(args.startup_timeout),
                *(['--auto-start'] if args.auto_start else []),
            ],
            cwd=str(ROOT),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    WATCH_PID_FILE.write_text(f'{proc.pid}\n', encoding='utf-8')
    print(f'poll_dashboard_health daemon started with pid {proc.pid}')
    return 0


def stop_daemon() -> int:
    if not WATCH_PID_FILE.exists():
        print('poll_dashboard_health daemon not running')
        return 0
    try:
        pid = int(WATCH_PID_FILE.read_text(encoding='utf-8').strip())
    except Exception:
        WATCH_PID_FILE.unlink(missing_ok=True)
        print('stale watcher pid file removed')
        return 0
    if not process_alive(pid):
        WATCH_PID_FILE.unlink(missing_ok=True)
        print('stale watcher pid file removed')
        return 0
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + 5
    while time.time() < deadline and process_alive(pid):
        time.sleep(0.2)
    if process_alive(pid):
        os.kill(pid, signal.SIGKILL)
    WATCH_PID_FILE.unlink(missing_ok=True)
    print(f'poll_dashboard_health daemon stopped (pid {pid})')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='Poll POLARIS dashboard health and emit runtime health JSON')
    parser.add_argument('--interval', type=float, default=5.0, help='Polling interval seconds for watch mode')
    parser.add_argument('--timeout', type=float, default=2.0, help='HTTP timeout seconds')
    parser.add_argument('--watch', action='store_true', help='Continuously poll until interrupted')
    parser.add_argument('--auto-start', action='store_true', help='Auto-start polaris_dashboard.py when metadata or live process is missing')
    parser.add_argument('--startup-timeout', type=float, default=5.0, help='Seconds to wait for dashboard metadata after auto-start')
    parser.add_argument('--daemon', action='store_true', help='Launch this poller as a detached background daemon')
    parser.add_argument('--stop-daemon', action='store_true', help='Stop the detached poller daemon')
    args = parser.parse_args()

    if args.stop_daemon:
        return stop_daemon()
    if args.daemon:
        return start_daemon(args)
    if args.watch:
        return watch_loop(args.interval, args.timeout, args.auto_start, args.startup_timeout)
    return run_once(args.timeout, auto_start=args.auto_start, startup_timeout=args.startup_timeout)


if __name__ == '__main__':
    sys.exit(main())
