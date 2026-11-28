# -*- coding: utf-8 -*-
"""
唯一数据资产自动备份。

每次主链运行后，将 P0/P1/P2 快照到 output/_backup/YYYY-MM-DD/。
P3 大文件仅周日硬链接（BACKUP_P3=1 强制）。scores_all.csv 已停更，不备份。
保留 30 天滚动窗口，可通过 SKIP_BACKUP=1 跳过。既有肥备份不自动删。

文件清单来源：UNIQUE_DATA_BACKUP_PLAN.md
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ── 17 个唯一数据文件 ──────────────────────────────────────────────
# P0 — 持仓与净值（不可重建）
P0_FILES = [
    "data/holdings.json",
    "data/dual_account_holdings.json",
    "data/guardian_targets.json",
    "data/long_portfolio_nav_state.json",
]

# P1 — 竞赛与配置（难重建）
P1_FILES = [
    "data/council_nav_log.csv",
    "data/focus_watchlist.json",
    "data/execution_prefs.json",
]

# P2 — 生成输出（可重算但耗时）
P2_FILES = [
    "output/recap/daily_recap_latest.md",
    "output/guardian/guardian_latest.md",
    "output/market_gate_status.json",
    "output/market_crisis_alert.json",
    "output/unified/master_aggregated.json",
    "output/unified/daily_lens_report.md",
]

# P3 — 可从原始数据重算（大文件）。scores_all.csv 停在 2026-05-29，不进备份。
P3_FILES = [
    "data/input_data_with_factors.csv",
    "data/index_000300_daily_full.csv",
    "data/moneyflow_hsgt_daily.csv",
]

# SQLite 行情库（分钟线/日线）。WAL 模式下不能直接 copy 文件，
# 需用 sqlite3 备份 API 生成一致性快照。可重拉但限频慢，每日备份。
SQLITE_FILES = [
    "data/minute_db/pool_1min.sqlite",
    "data/minute_db/pool_daily.sqlite",
]

ALL_FILES = P0_FILES + P1_FILES + P2_FILES
KEEP_DAYS = 30
P3_WEEKDAY = 6  # 周日才拷 P3；BACKUP_P3=1 强制，=0 永不


def should_backup_p3(now: datetime | None = None) -> bool:
    env = os.environ.get("BACKUP_P3", "").strip()
    if env == "1":
        return True
    if env == "0":
        return False
    return (now or datetime.now()).weekday() == P3_WEEKDAY


def _dest_path(backup_dir: Path, rel: str) -> Path:
    dst = backup_dir / Path(rel).name
    if dst.exists() or dst.is_symlink():
        parts = rel.split("/")
        prefix = "_".join(parts[:-1])
        dst = backup_dir / f"{prefix}__{Path(rel).name}"
    return dst


def _copy_one(src: Path, dst: Path, *, hardlink: bool) -> None:
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    if hardlink:
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def _backup_sqlite(src: Path, dst: Path) -> bool:
    """SQLite 一致性快照（处理 WAL），失败返回 False。"""
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        src_con = sqlite3.connect(str(src))
        dst_con = sqlite3.connect(str(dst))
        src_con.backup(dst_con)
        dst_con.close()
        src_con.close()
        return True
    except Exception:
        return False


def run() -> None:
    """执行备份：P0/P1/P2 每日 copy；P3 仅周日硬链接（文件日更时仍占新 inode）。"""
    if os.environ.get("SKIP_BACKUP", "0") == "1":
        print("⏭️  SKIP_BACKUP=1，跳过唯一数据备份")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    backup_dir = ROOT / "output" / "_backup" / today
    backup_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    skipped = 0
    linked = 0
    for rel in ALL_FILES:
        src = ROOT / rel
        if not src.exists():
            skipped += 1
            continue
        dst = _dest_path(backup_dir, rel)
        _copy_one(src, dst, hardlink=False)
        copied += 1

    sqlite_ok = 0
    for rel in SQLITE_FILES:
        src = ROOT / rel
        if not src.exists():
            skipped += 1
            continue
        dst = _dest_path(backup_dir, rel)
        if _backup_sqlite(src, dst):
            sqlite_ok += 1
            copied += 1
        else:
            skipped += 1

    p3_note = "P3跳过(非周日)"
    if should_backup_p3():
        p3_ok = 0
        for rel in P3_FILES:
            src = ROOT / rel
            if not src.exists():
                skipped += 1
                continue
            dst = _dest_path(backup_dir, rel)
            _copy_one(src, dst, hardlink=True)
            linked += 1
            p3_ok += 1
        p3_note = f"P3硬链{p3_ok}个"

    # 清理超过保留天数的旧备份
    cutoff = datetime.now().timestamp() - KEEP_DAYS * 86400
    cleaned = 0
    backup_root = ROOT / "output" / "_backup"
    if backup_root.exists():
        for d in backup_root.iterdir():
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d)
                cleaned += 1

    p0_ok = all((ROOT / f).exists() for f in P0_FILES)
    status = "✅" if p0_ok else "⚠️ P0文件缺失"
    print(
        f"💾 唯一数据备份：{copied} 个文件 → {backup_dir}（{status}，{p3_note}，SQLite快照 {sqlite_ok}）"
        + (f"，硬链 {linked}" if linked else "")
        + (f"，跳过 {skipped} 个不存在" if skipped else "")
        + (f"，清理 {cleaned} 个过期备份（>{KEEP_DAYS}天）" if cleaned else "")
    )


if __name__ == "__main__":
    run()
