# -*- coding: utf-8 -*-
"""predeal_bury cache refresh rules. No production writes."""
from __future__ import annotations

import pandas as pd

from predeal_bury_lens import _need_fetch_codes


def test_stale_date_refetches_all_codes() -> None:
    cached = pd.DataFrame(
        {
            "ts_code": ["AAA.SZ", "BBB.SZ"],
            "trade_date": ["20260821", "20260821"],
        }
    )
    need = _need_fetch_codes(["AAA.SZ", "BBB.SZ"], cached, "20260904", refresh=False)
    assert need == ["AAA.SZ", "BBB.SZ"]


def test_fresh_cache_only_fetches_missing() -> None:
    cached = pd.DataFrame(
        {
            "ts_code": ["AAA.SZ"],
            "trade_date": ["20260904"],
        }
    )
    need = _need_fetch_codes(["AAA.SZ", "BBB.SZ"], cached, "20260904", refresh=False)
    assert need == ["BBB.SZ"]


def test_refresh_flag_fetches_all() -> None:
    cached = pd.DataFrame({"ts_code": ["AAA.SZ"], "trade_date": ["20260904"]})
    need = _need_fetch_codes(["AAA.SZ"], cached, "20260904", refresh=True)
    assert need == ["AAA.SZ"]


if __name__ == "__main__":
    test_stale_date_refetches_all_codes()
    test_fresh_cache_only_fetches_missing()
    test_refresh_flag_fetches_all()
    print("ok")
