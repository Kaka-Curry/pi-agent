"""Recovered baseline runner.
Stage-7 recovery version with non-interactive safe mode,
environment-aware execution, ML branch validation, and report generation.
"""
from __future__ import annotations
import argparse, csv, importlib, io, json, os, re, subprocess, sys, traceback
import importlib.util
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
PYTHON_BIN = ROOT / '.venv' / 'bin' / 'python'
PYTHON_CMD = str(PYTHON_BIN) if PYTHON_BIN.exists() else sys.executable
OUTPUT_DIR = ROOT / 'output'
REPORT_MD = OUTPUT_DIR / 'recovery_report.md'
ML_BRANCH_REPORT = OUTPUT_DIR / 'ml_branch_validation.json'
LOCAL_INPUTS = [ROOT / 'data' / 'input_data_with_factors.csv', ROOT / 'data' / 'all_a' / 'panel_long.parquet', ROOT / 'output' / 'signal_demo_all.csv']
OUTPUT_CANDIDATES = [ROOT / 'output' / 'signal_demo_all.csv', ROOT / 'output' / 'signal_demo_top10.csv', ROOT / 'output' / 'signal_demo_top10_baseline.csv', ROOT / 'output' / 'tomorrow_position_action_plan.md', ROOT / 'output' / 'daily_brief.md', ROOT / 'output' / 'daily_signal_report_v2_ollama.md', REPORT_MD, ML_BRANCH_REPORT]
PROXY_ENV_KEYS = ['HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy']


@dataclass
class ProbeResult:
    module: str
    exists: bool
    imported: bool
    entrypoints: List[str]
    error: Optional[str] = None


CANDIDATES: Dict[str, List[str]] = {'score': ['ml_daily_score','pipeline_v13','scoring_common'], 'signal': ['signal_demo','run_real_world_signal','ml_nextday_limitup','ml_tail_buy','ml_limit_upside'], 'action-plan': ['generate_position_action_plan','daily_brief','portfolio_risk','position_layer']}
COMMON_ENTRYPOINTS = ['main','run','predict','train','build_dataset','load_data','load_panel','generate']


def safe_import(name: str): return importlib.import_module(name)


def inspect_module(name: str) -> ProbeResult:
    path = ROOT / f'{name}.py'
    if not path.exists():
        return ProbeResult(module=name, exists=False, imported=False, entrypoints=[])
    try:
        mod = safe_import(name)
        return ProbeResult(module=name, exists=True, imported=True, entrypoints=[ep for ep in COMMON_ENTRYPOINTS if hasattr(mod, ep)])
    except Exception as e:
        return ProbeResult(module=name, exists=True, imported=False, entrypoints=[], error=f'{type(e).__name__}: {e}')


def call_if_zero_arg(fn: Callable[..., Any]) -> Any:
    import inspect
    sig = inspect.signature(fn)
    required = [p for p in sig.parameters.values() if p.default is inspect._empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    if required:
        raise TypeError(f'call skipped: requires args {[p.name for p in required]}')
    return fn()


def _jsonable(x: Any) -> Any:
    try:
        json.dumps(x)
        return x
    except Exception:
        return repr(x)


def local_input_status() -> Dict[str, bool]: return {str(path): path.exists() for path in LOCAL_INPUTS}


def output_status() -> Dict[str, bool]: return {str(path): path.exists() for path in OUTPUT_CANDIDATES}


def is_offline_ready() -> bool: return any(local_input_status().values())


def sanitize_proxy_env() -> Dict[str, Optional[str]]:
    before = {k: os.environ.get(k) for k in PROXY_ENV_KEYS if os.environ.get(k)}
    for k in PROXY_ENV_KEYS:
        os.environ.pop(k, None)
    os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')
    os.environ.setdefault('no_proxy', '127.0.0.1,localhost')
    return before


def entry_env_snapshot() -> Dict[str, Any]:
    return {
        'sys_executable': sys.executable,
        'python_cmd': PYTHON_CMD,
        'cwd': os.getcwd(),
        'argv': sys.argv,
        'path_head': os.environ.get('PATH', '').split(os.pathsep)[:8],
        'VIRTUAL_ENV': os.environ.get('VIRTUAL_ENV'),
        'PYTHONPATH': os.environ.get('PYTHONPATH'),
        'shell': os.environ.get('SHELL'),
        'interactive_guess': bool(os.environ.get('PS1')),
    }


def runtime_env_snapshot() -> Dict[str, Any]:
    joblib_spec = importlib.util.find_spec('joblib')
    return {
        'python_cmd': PYTHON_CMD,
        'sys_executable': sys.executable,
        'python_bin_exists': PYTHON_BIN.exists(),
        'venv_active': Path(sys.executable).resolve() == PYTHON_BIN.resolve() if PYTHON_BIN.exists() else False,
        'joblib_available': joblib_spec is not None,
        'cwd': os.getcwd(),
        'VIRTUAL_ENV': os.environ.get('VIRTUAL_ENV'),
        'PYTHONPATH': os.environ.get('PYTHONPATH'),
        'PATH_head': os.environ.get('PATH', '').split(os.pathsep)[:8],
    }


def maybe_run_subprocess_module(mod_name: str, entrypoint: str) -> Dict[str, Any]:
    if entrypoint != 'main' or sys.executable == PYTHON_CMD:
        raise RuntimeError('subprocess fallback not applicable')
    env = os.environ.copy()
    env.pop('PYTHONPATH', None)
    for key in PROXY_ENV_KEYS:
        env.pop(key, None)
    env.setdefault('NO_PROXY', '127.0.0.1,localhost')
    env.setdefault('no_proxy', '127.0.0.1,localhost')
    cmd = [PYTHON_CMD, '-c', (
        'import json, importlib; '
        f'm=importlib.import_module({mod_name!r}); '
        'r=m.main(); '
        'print(json.dumps(r, ensure_ascii=False, default=str))'
    )]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=180)
    detail: Dict[str, Any] = {
        'command': cmd,
        'returncode': proc.returncode,
        'stdout_head': '\n'.join(proc.stdout.splitlines()[:120]),
        'stderr_head': '\n'.join(proc.stderr.splitlines()[:120]),
        'mode': 'subprocess',
    }
    if proc.returncode != 0:
        raise RuntimeError(f'subprocess failed rc={proc.returncode}: {detail["stderr_head"] or detail["stdout_head"]}')
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if lines:
        try:
            detail['return_value'] = json.loads(lines[-1])
        except Exception:
            detail['return_value'] = lines[-1]
    return detail


def run_entrypoint_capture(mod_name: str, entrypoint: str) -> Dict[str, Any]:
    try:
        mod = safe_import(mod_name)
        fn = getattr(mod, entrypoint)
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            out = call_if_zero_arg(fn)
        return {
            'return_value': _jsonable(out),
            'stdout_head': '\n'.join(buf_out.getvalue().splitlines()[:120]),
            'stderr_head': '\n'.join(buf_err.getvalue().splitlines()[:120]),
            'mode': 'inprocess',
        }
    except ModuleNotFoundError as e:
        if Path(sys.executable).resolve() != Path(PYTHON_CMD).resolve() and e.name == 'joblib':
            return maybe_run_subprocess_module(mod_name, entrypoint)
        raise


def run_signal(offline_only: bool = True) -> Dict[str, Any]:
    sanitize_proxy_env()
    ordered = ['signal_demo'] if offline_only else ['signal_demo', 'run_real_world_signal']
    ordered += ['ml_nextday_limitup', 'ml_tail_buy', 'ml_limit_upside']
    probes = [inspect_module(m) for m in ordered]
    out: Dict[str, Any] = {
        'mode': 'signal',
        'python_cmd': PYTHON_CMD,
        'runtime_env': runtime_env_snapshot(),
        'offline_only': offline_only,
        'offline_ready': is_offline_ready(),
        'local_inputs': local_input_status(),
        'probes': [asdict(p) for p in probes],
        'selected': None,
        'status': 'no-runnable-module',
        'detail': None,
    }
    for p in probes:
        if not p.imported or 'main' not in p.entrypoints:
            continue
        try:
            payload = run_entrypoint_capture(p.module, 'main')
            out.update({'selected': p.module, 'entrypoint': 'main', 'status': 'ok', 'detail': payload})
            return out
        except BaseException as e:
            out.update({
                'selected': p.module,
                'entrypoint': 'main',
                'status': 'entrypoint-failed',
                'detail': {
                    'error': f'{type(e).__name__}: {e}',
                    'traceback': traceback.format_exc().splitlines()[:60],
                },
            })
            continue
    return out


def run_action_chain() -> List[Dict[str, Any]]:
    chain = []
    for mod_name in ['generate_position_action_plan', 'daily_brief', 'portfolio_risk']:
        probe = inspect_module(mod_name)
        step: Dict[str, Any] = {'module': mod_name, 'probe': asdict(probe), 'status': 'skipped'}
        if probe.imported and 'main' in probe.entrypoints:
            try:
                step.update({'status': 'ok', 'detail': run_entrypoint_capture(mod_name, 'main')})
            except BaseException as e:
                step.update({
                    'status': 'failed',
                    'detail': {
                        'error': f'{type(e).__name__}: {e}',
                        'traceback': traceback.format_exc().splitlines()[:60],
                    },
                })
        chain.append(step)
    return chain


def run_ml_branch_validation() -> Dict[str, Any]:
    try:
        import recovered_ml_branches as branches
        payload = branches.validate_all()
        ML_BRANCH_REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        return payload
    except BaseException as e:
        return {
            'status': 'failed',
            'error': f'{type(e).__name__}: {e}',
            'traceback': traceback.format_exc().splitlines()[:40],
        }


def read_top10_rows(limit: int = 10) -> List[Dict[str, str]]:
    path = OUTPUT_DIR / 'signal_demo_top10.csv'
    if not path.exists():
        return []
    with path.open('r', encoding='utf-8', errors='ignore', newline='') as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            rows.append(row)
            if len(rows) >= limit:
                break
        return rows


def read_plan_excerpt(max_lines: int = 80) -> str:
    path = OUTPUT_DIR / 'tomorrow_position_action_plan.md'
    if not path.exists():
        return 'N/A'
    return '\n'.join(path.read_text(encoding='utf-8', errors='ignore').splitlines()[:max_lines])


def read_validation_summary() -> List[str]:
    """Read existing validation artifacts without rerunning any backtest."""
    lines: List[str] = ['', '## Strategy Validation (Existing Artifacts)', '']
    cache = OUTPUT_DIR / 'cache' / 'backtest_v3_scored_panel.parquet'
    if cache.exists():
        lines.append(f'- Scored-panel cache: complete existing artifact at `{cache}` ({cache.stat().st_size} bytes); no rescore performed.')
    else:
        lines.append(f'- Scored-panel cache: not found at `{cache}`.')

    wf_path = OUTPUT_DIR / 'backtest_v3_walk_forward.csv'
    try:
        with wf_path.open(encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))
        required = {'segment_in', 'segment_out', 'v2_out_sharpe', 'v3_out_sharpe', 'v2_out_max_drawdown', 'v3_out_max_drawdown'}
        if rows and required.issubset(rows[0]):
            lines.append(f'- Walk-forward: {len(rows)} existing out-of-sample fold(s), read-only.')
            for row in rows:
                lines.append(
                    f"- Fold {row['segment_in']}->{row['segment_out']}: v2/v3 out Sharpe "
                    f"{float(row['v2_out_sharpe']):.3f}/{float(row['v3_out_sharpe']):.3f}; "
                    f"v2/v3 max drawdown {float(row['v2_out_max_drawdown']):.3f}/{float(row['v3_out_max_drawdown']):.3f}."
                )
        else:
            lines.append(f'- Walk-forward: unavailable or required columns missing in `{wf_path}`.')
    except (OSError, UnicodeError, csv.Error, ValueError, KeyError) as e:
        lines.append(f'- Walk-forward: unavailable ({type(e).__name__}); recovery continues.')

    hit_path = OUTPUT_DIR / 'backtest' / 'walkforward_hit1d_report.md'
    try:
        text = hit_path.read_text(encoding='utf-8', errors='ignore')
        pattern = re.compile(r'^\\| seg(\\d+)_v([23]) \\|.*?\\|\\s*([0-9.]+)\\s*\\|.*?\\|\\s*(\\d+)\\s*\\|\\s*v[23]\\s*\\|', re.M)
        values = {(seg, ver): hit for seg, ver, hit, _ in pattern.findall(text)}
        if values:
            lines.append('- Top-10 next-day hit_1d (v2/v3): ' + '; '.join(
                f"segment {seg} {values.get((seg, '2'), 'N/A')}/{values.get((seg, '3'), 'N/A')}" for seg in sorted({s for s, _ in values})
            ) + '.')
        else:
            lines.append(f'- Top-10 hit_1d: unavailable or unparseable in `{hit_path}`.')
    except OSError as e:
        lines.append(f'- Top-10 hit_1d: unavailable ({type(e).__name__}); recovery continues.')

    lines += [
        '- Gate: v3 may enter paper tracking / controlled observation; this is not automatic live trading or automatic position increases.',
        '- Risk: unusually high Sharpe requires follow-up checks of annualization, turnover, transaction costs, slippage, limit-up/limit-down and suspension tradability, PIT/look-ahead leakage, and survivorship bias.',
    ]
    return lines


def write_recovery_report(payload: Dict[str, Any]) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    top10 = read_top10_rows(10)
    plan_excerpt = read_plan_excerpt(80)
    lines: List[str] = []
    lines += [
        '# Recovery Report',
        '',
        f'- Root: `{ROOT}`',
        f'- Python: `{PYTHON_CMD}`',
        f'- Runtime executable: `{sys.executable}`',
        f'- Offline ready: `{payload.get("offline_ready")}`',
        '',
        '## Entry Environment',
        '',
    ]
    for k, v in (payload.get('entry_env') or entry_env_snapshot()).items():
        lines.append(f'- {k}: `{v}`')
    lines += [
        '',
        '## Runtime Environment',
        '',
    ]
    env_info = payload.get('signal', {}).get('runtime_env') or runtime_env_snapshot()
    for k, v in env_info.items():
        lines.append(f'- {k}: `{v}`')
    lines += [
        '',
        '## Stage Status',
        '',
    ]
    for name, info in (payload.get('stage_status') or {}).items():
        lines.append(f'- {name}: `{info.get("status")}`')
    lines += [
        '',
        '## Signal Status',
        '',
        f'- Status: `{payload.get("signal", {}).get("status")}`',
        f'- Selected module: `{payload.get("signal", {}).get("selected")}`',
        f'- Entrypoint: `{payload.get("signal", {}).get("entrypoint")}`',
        f'- Execution mode: `{payload.get("signal", {}).get("detail", {}).get("mode")}`',
        '',
        '## Top10 Signals',
        '',
    ]
    if top10:
        preferred = ['ts_code', 'name', 'rank_today_v3', 'score_v3', 'action', 'pool_kind']
        cols = [c for c in preferred if c in top10[0]] or list(top10[0].keys())[:6]
        lines.append('| ' + ' | '.join(cols) + ' |')
        lines.append('| ' + ' | '.join(['---'] * len(cols)) + ' |')
        for row in top10:
            lines.append('| ' + ' | '.join(str(row.get(c, '')).replace('\n', ' ') for c in cols) + ' |')
    else:
        lines.append('No top10 signal file found.')
    lines += ['', '## Action Plan Excerpt', '', '```md', plan_excerpt, '```', '', '## ML Branch Validation', '']
    mlv = payload.get('ml_branch_validation', {})
    if isinstance(mlv, dict) and mlv:
        lines += ['| module | status | note |', '| --- | --- | --- |']
        for name, info in mlv.items():
            note = str(info.get('notes') or info.get('error') or '').replace('\n', ' ')[:120]
            lines.append(f'| {name} | {info.get("status")} | {note} |')
    else:
        lines.append('No ML branch validation results.')
    lines += read_validation_summary()
    lines += ['', '## Output Files', '']
    for p in OUTPUT_CANDIDATES:
        if p.exists():
            lines.append(f'- `{p}`')
    lines += ['', '## Action Chain Status', '']
    for step in payload.get('action_chain', []):
        lines.append(f'- `{step.get("module")}`: `{step.get("status")}`')
    REPORT_MD.write_text('\n'.join(lines), encoding='utf-8')
    return str(REPORT_MD)


def run_stage(name: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    try:
        result = fn()
        return {'status': 'ok', 'result': result}
    except SystemExit as e:
        return {
            'status': 'system_exit',
            'code': e.code,
            'error': f'SystemExit: {e.code}',
            'traceback': traceback.format_exc().splitlines()[:80],
        }
    except BaseException as e:
        return {
            'status': 'failed',
            'error': f'{type(e).__name__}: {e}',
            'traceback': traceback.format_exc().splitlines()[:80],
        }


def run_full_recovery() -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        'mode': 'full-recovery',
        'root': str(ROOT),
        'python_cmd': PYTHON_CMD,
        'entry_env': entry_env_snapshot(),
        'runtime_env': runtime_env_snapshot(),
        'offline_ready': is_offline_ready(),
        'local_inputs': local_input_status(),
        'outputs': output_status(),
        'stage_status': {},
    }

    signal_stage = run_stage('signal', lambda: run_signal(offline_only=True))
    payload['stage_status']['signal'] = {k: v for k, v in signal_stage.items() if k != 'result'}
    payload['signal'] = signal_stage.get('result', {'status': signal_stage['status'], 'detail': signal_stage})

    action_stage = run_stage('action_chain', run_action_chain)
    payload['stage_status']['action_chain'] = {k: v for k, v in action_stage.items() if k != 'result'}
    payload['action_chain'] = action_stage.get('result', []) if action_stage['status'] == 'ok' else [{
        'module': 'action_chain',
        'status': action_stage['status'],
        'detail': {k: v for k, v in action_stage.items() if k != 'result'},
    }]

    ml_stage = run_stage('ml_branch_validation', run_ml_branch_validation)
    payload['stage_status']['ml_branch_validation'] = {k: v for k, v in ml_stage.items() if k != 'result'}
    payload['ml_branch_validation'] = ml_stage.get('result', {'status': ml_stage['status'], 'detail': ml_stage})

    report_stage = run_stage('write_recovery_report', lambda: write_recovery_report(payload))
    payload['stage_status']['write_recovery_report'] = {k: v for k, v in report_stage.items() if k != 'result'}
    payload['report_path'] = report_stage.get('result')

    payload['outputs'] = output_status()
    statuses = [info.get('status') for info in payload['stage_status'].values()]
    payload['status'] = 'ok' if all(s == 'ok' for s in statuses) else 'partial-failure'
    return payload


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description='Recovered baseline runner for adjacent-module reconstruction')
    p.add_argument('--mode', choices=['inspect', 'score', 'signal', 'action-plan', 'full-recovery'], default='full-recovery')
    p.add_argument('--offline-only', action='store_true')
    p.add_argument('--non-interactive-safe', action='store_true', help='force structured stage capture for non-interactive shell runs')
    return p


def main() -> int:
    args = None
    try:
        args = build_parser().parse_args()
        if args.mode == 'inspect':
            payload = {
                'root': str(ROOT),
                'python_cmd': PYTHON_CMD,
                'entry_env': entry_env_snapshot(),
                'runtime_env': runtime_env_snapshot(),
                'offline_ready': is_offline_ready(),
                'local_inputs': local_input_status(),
                'outputs': output_status(),
                'modes': {mode: [asdict(inspect_module(m)) for m in mods] for mode, mods in CANDIDATES.items()},
            }
        elif args.mode == 'signal':
            payload = run_signal(offline_only=args.offline_only or True)
        elif args.mode == 'action-plan':
            payload = {'mode': 'action-plan', 'chain': run_action_chain(), 'outputs': output_status(), 'entry_env': entry_env_snapshot(), 'runtime_env': runtime_env_snapshot()}
        elif args.mode == 'score':
            payload = {'mode': 'score', 'probes': [asdict(inspect_module(m)) for m in CANDIDATES['score']], 'entry_env': entry_env_snapshot(), 'runtime_env': runtime_env_snapshot()}
        else:
            payload = run_full_recovery()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if args.non_interactive_safe and payload.get('status') == 'partial-failure':
            return 0
        return 0 if payload.get('status', 'ok') in ('ok', 'partial-failure') else 1
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code in (None, '') else 1)
        if code == 0:
            return 0
        print(json.dumps({'status': 'fatal-system-exit', 'code': code, 'entry_env': entry_env_snapshot(), 'traceback': traceback.format_exc()}, ensure_ascii=False, indent=2))
        return 0 if getattr(args, 'non_interactive_safe', False) else code
    except BaseException as e:
        print(json.dumps({'status': 'fatal', 'error': f'{type(e).__name__}: {e}', 'entry_env': entry_env_snapshot(), 'traceback': traceback.format_exc()}, ensure_ascii=False, indent=2))
        return 0 if getattr(locals().get('args', None), 'non_interactive_safe', False) else 1


if __name__ == '__main__':
    raise SystemExit(main())
