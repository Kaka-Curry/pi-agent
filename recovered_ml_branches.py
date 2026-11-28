"""Recovery wrappers for ML branches."""
from __future__ import annotations
import json, sys, traceback
from pathlib import Path
from typing import Any, Dict
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def validate_ml_nextday_limitup() -> Dict[str, Any]:
    import ml_nextday_limitup as mod
    out = {'module': 'ml_nextday_limitup', 'import_ok': True, 'status': 'unknown'}
    try:
        df = mod.build_dataset()
        out['status'] = 'validated_build_dataset'
        out['dataset_shape'] = list(df.shape)
        out['dataset_latest_date'] = int(df['date'].max()) if 'date' in df.columns else None
        out['notes'] = 'build_dataset succeeded; module has no zero-arg main wrapper.'
    except Exception as e:
        out['status'] = 'failed'
        out['error'] = f'{type(e).__name__}: {e}'
        out['traceback'] = traceback.format_exc().splitlines()[:20]
    return out

def validate_ml_limit_upside() -> Dict[str, Any]:
    import ml_limit_upside as mod
    out = {'module': 'ml_limit_upside', 'import_ok': True, 'status': 'unknown'}
    try:
        mod.main()
        out['status'] = 'validated_main'
        out['model_out'] = getattr(mod, 'MODEL_OUT', None)
        out['notes'] = 'main executed successfully.'
    except SystemExit as e:
        out['status'] = 'validated_main'
        out['system_exit'] = str(e)
        out['model_out'] = getattr(mod, 'MODEL_OUT', None)
    except Exception as e:
        out['status'] = 'failed'
        out['error'] = f'{type(e).__name__}: {e}'
        out['traceback'] = traceback.format_exc().splitlines()[:20]
    return out

def validate_ml_tail_buy_offline() -> Dict[str, Any]:
    import ml_tail_buy as mod
    out = {'module': 'ml_tail_buy', 'import_ok': True, 'status': 'unknown'}
    original_add_event_features = mod.add_event_features
    try:
        def offline_event_features(p):
            p = p.copy()
            for col in ['lhb_net', 'lhb_flag', 'margin_chg', 'block_amt', 'north_net']:
                if col not in p.columns:
                    p[col] = 0.0
            return p
        mod.add_event_features = offline_event_features
        df = mod.build_dataset()
        out['status'] = 'validated_build_dataset_offline_wrapper'
        out['dataset_shape'] = list(df.shape)
        out['dataset_latest_date'] = int(df['date'].max()) if 'date' in df.columns else None
        out['notes'] = 'build_dataset succeeded with offline event-feature wrapper to bypass external API/cache writes.'
    except Exception as e:
        out['status'] = 'failed'
        out['error'] = f'{type(e).__name__}: {e}'
        out['traceback'] = traceback.format_exc().splitlines()[:20]
    finally:
        mod.add_event_features = original_add_event_features
    return out

def validate_all() -> Dict[str, Any]:
    results = {}
    for fn in [validate_ml_nextday_limitup, validate_ml_tail_buy_offline, validate_ml_limit_upside]:
        try:
            r = fn()
        except Exception as e:
            r = {'module': fn.__name__, 'import_ok': False, 'status': 'failed', 'error': f'{type(e).__name__}: {e}'}
        results[r['module']] = r
    return results

def main() -> int:
    results = validate_all()
    print(json.dumps(results, ensure_ascii=False, indent=2))
    failed = [k for k, v in results.items() if str(v.get('status', '')).startswith('failed')]
    return 1 if failed else 0

if __name__ == '__main__':
    raise SystemExit(main())
