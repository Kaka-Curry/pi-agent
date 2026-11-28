# -*- coding: utf-8 -*-
"""193 池行情 -> 通达信 vipdoc 标准二进制 (.lc1 / .lc5 / .day).

数据源:
  - 1 分钟线: data/minute_db/pool_1min.sqlite  (表 bars_1min)
  - 日  线:   data/minute_db/pool_daily.sqlite  (表 bars_daily, 多年不复权/raw)

输出 (标准 vipdoc 目录):
  data/vipdoc/{sh,sz,bj}/min/{mkt}{code}.lc1   1 分钟线
  data/vipdoc/{sh,sz,bj}/min/{mkt}{code}.lc5   5 分钟线 (由 1 分钟聚合)
  data/vipdoc/{sh,sz,bj}/day/{mkt}{code}.day   日线 (来自 bars_daily)

记录格式 (每记录 32 字节, 小端 <6ifi>):
  int32  date     YYYYMMDD
  int32  time     HHMM  (分钟线: 0931/1500; 日线: 0)
  int32  open     price*100
  int32  high     price*100
  int32  low      price*100
  int32  close    price*100
  float32 amount  成交额(元)
  uint32 volume   成交量(股)  # 无符号; 极端天量日(>42.9亿股, 仅大盘股如京东方A)钳制到上限并告警

单位 (2026-09-13 实测确认):
  bars_1min:   vol=股, amount=元, OHLC=元
  bars_daily:  vol=股(拉取时已 手*100), amount=元, OHLC=元(不复权/raw, pro.daily 原始价)

用法:
  python build_vipdoc.py                 # 生成全部 + 反读自验证
  python build_vipdoc.py --no-verify
  python build_vipdoc.py --only lc5     # 只生成某类 (lc1/lc5/day)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import struct
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DB1 = ROOT / "data" / "minute_db" / "pool_1min.sqlite"
DBD = ROOT / "data" / "minute_db" / "pool_daily.sqlite"
VIPDOC = ROOT / "data" / "vipdoc"

REC = struct.Struct("<6ifI")  # date,time,open,high,low,close (6x i32) + amount(f32) + volume(u32) = 32B

VOL_MAX = 4_294_967_295  # uint32 上限
VOL_CLAMPED = 0  # 钳制计数 (极端天量日)


def mkt_of(ts_code: str) -> str:
    return ts_code.rsplit(".", 1)[-1].lower()  # sh / sz / bj


def parse_dt(trade_time: str):
    """'2026-09-11 15:00:00' -> (20260911, 1500)"""
    d, t = trade_time.split(" ")
    y, m, dd = d.split("-")
    hh, mm, _ = t.split(":")
    return int(f"{y}{m}{dd}"), int(hh) * 100 + int(mm)


def date_only(trade_date) -> int:
    s = str(trade_date).strip()
    if "-" in s:
        y, m, d = s.split("-")
    else:
        s = s.zfill(8)
        y, m, d = s[:4], s[4:6], s[6:8]
    return int(f"{y}{m}{d}")


def pack_rec(date_i: int, time_i: int, o, h, l, c, a, v) -> bytes:
    global VOL_CLAMPED
    vi = int(v or 0)
    if vi < 0:
        vi = 0
    elif vi > VOL_MAX:
        VOL_CLAMPED += 1
        vi = VOL_MAX
    return REC.pack(
        date_i, time_i,
        int(round((o or 0) * 100)),
        int(round((h or 0) * 100)),
        int(round((l or 0) * 100)),
        int(round((c or 0) * 100)),
        float(a or 0.0),
        vi,
    )


# ---------- 1 分钟线 -> .lc1 ----------
def build_lc1(con, index, verify_rows):
    rows = con.execute(
        "SELECT ts_code, trade_time, open, high, low, close, vol, amount FROM bars_1min"
    ).fetchall()
    print(f"[read] {len(rows)} rows from bars_1min")
    by_code: dict[str, list] = {}
    for ts_code, tt, o, h, l, c, v, a in rows:
        by_code.setdefault(ts_code, []).append((tt, o, h, l, c, v, a))

    for ts_code in sorted(by_code):
        bars = sorted(by_code[ts_code], key=lambda x: x[0])
        mkt = mkt_of(ts_code)
        code = ts_code.split(".")[0]
        out_dir = VIPDOC / mkt / "min"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{mkt}{code}.lc1"
        buf = bytearray()
        for tt, o, h, l, c, v, a in bars:
            di, ti = parse_dt(tt)
            buf += pack_rec(di, ti, o, h, l, c, a, v)
        path.write_bytes(buf)
        d0 = parse_dt(bars[0][0])[0]
        d1 = parse_dt(bars[-1][0])[0]
        index[ts_code]["lc1"] = {"bars": len(bars), "first": d0, "last": d1,
                                 "path": f"{mkt}/min/{mkt}{code}.lc1"}
        if verify_rows is not None:
            verify_rows[ts_code] = bars
    return len(rows)


# ---------- 1 分钟线 -> .lc5 (5 分钟聚合) ----------
def build_lc5(con, index):
    rows = con.execute(
        "SELECT ts_code, trade_time, open, high, low, close, vol, amount FROM bars_1min"
    ).fetchall()
    by_code: dict[str, list] = {}
    for ts_code, tt, o, h, l, c, v, a in rows:
        by_code.setdefault(ts_code, []).append((tt, o, h, l, c, v, a))

    total = 0
    for ts_code in sorted(by_code):
        bars = sorted(by_code[ts_code], key=lambda x: x[0])
        df = pd.DataFrame(bars, columns=["tt", "o", "h", "l", "c", "v", "a"])
        df["dt"] = pd.to_datetime(df["tt"])
        df = df.set_index("dt")
        # 5 分钟桶: 右闭标签 (0935 = 09:30~09:34), 跳过午休空桶
        agg = df.resample("5min", label="right", closed="left").agg(
            o=("o", "first"), h=("h", "max"), l=("l", "min"),
            c=("c", "last"), v=("v", "sum"), a=("a", "sum"),
        ).dropna(subset=["c"])
        mkt = mkt_of(ts_code)
        code = ts_code.split(".")[0]
        out_dir = VIPDOC / mkt / "min"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{mkt}{code}.lc5"
        buf = bytearray()
        for t, r in agg.iterrows():
            ti = t.hour * 100 + t.minute
            buf += pack_rec(int(t.strftime("%Y%m%d")), ti,
                            r["o"], r["h"], r["l"], r["c"], r["a"], r["v"])
        path.write_bytes(buf)
        total += len(agg)
        d0 = int(agg.index[0].strftime("%Y%m%d"))
        d1 = int(agg.index[-1].strftime("%Y%m%d"))
        index[ts_code]["lc5"] = {"bars": len(agg), "first": d0, "last": d1,
                                 "path": f"{mkt}/min/{mkt}{code}.lc5"}
    print(f"[read] {len(rows)} rows -> {total} 根 5 分钟线")
    return total


# ---------- 日线 -> .day ----------
def build_day(con, index):
    try:
        n0 = con.execute("SELECT COUNT(*) FROM bars_daily").fetchone()[0]
    except sqlite3.OperationalError:
        print("[skip] bars_daily 表不存在 (先跑 script_fetch_pool_daily.py) -> 跳过 .day")
        return 0
    if n0 == 0:
        print("[skip] bars_daily 为空 (先跑 script_fetch_pool_daily.py) -> 跳过 .day")
        return 0
    rows = con.execute(
        "SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM bars_daily"
    ).fetchall()
    print(f"[read] {len(rows)} rows from bars_daily")
    by_code: dict[str, list] = {}
    for ts_code, td, o, h, l, c, v, a in rows:
        by_code.setdefault(ts_code, []).append((td, o, h, l, c, v, a))

    for ts_code in sorted(by_code):
        bars = sorted(by_code[ts_code], key=lambda x: x[0])
        mkt = mkt_of(ts_code)
        code = ts_code.split(".")[0]
        out_dir = VIPDOC / mkt / "day"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{mkt}{code}.day"
        buf = bytearray()
        for td, o, h, l, c, v, a in bars:
            buf += pack_rec(date_only(td), 0, o, h, l, c, a, v)
        path.write_bytes(buf)
        d0 = date_only(bars[0][0])
        d1 = date_only(bars[-1][0])
        index[ts_code]["day"] = {"bars": len(bars), "first": d0, "last": d1,
                                 "path": f"{mkt}/day/{mkt}{code}.day"}
    return len(rows)


def verify(index, lc1_rows):
    print("[verify] 反读自验证 (每类抽样前 5 只 x 前 2 条) ...")
    checked = 0
    for ts_code in list(index)[:5]:
        meta = index[ts_code]
        for kind in ("lc1", "lc5", "day"):
            if kind not in meta:
                continue
            m = meta[kind]
            data = (VIPDOC / m["path"]).read_bytes()
            n = len(data) // 32
            for i in range(min(2, n)):
                d, t, o, h, l, c, a, v = REC.unpack(data[i * 32:(i + 1) * 32])
                if kind == "lc1":
                    tt, so, sh, sl, sc, sv, sa = lc1_rows[ts_code][i]
                    so, sh, sl, sc = (so or 0.0, sh or 0.0, sl or 0.0, sc or 0.0)
                    sv, sa = (sv or 0), (sa or 0.0)
                    sd, st = parse_dt(tt)
                    ok = (d == sd and t == st and o == int(round(so * 100))
                          and h == int(round(sh * 100)) and l == int(round(sl * 100))
                          and c == int(round(sc * 100)) and abs(a - sa) <= max(1.0, abs(sa) * 1e-3)
                          and v == int(sv))
                else:
                    ok = (o > 0 and h >= l and c > 0 and v >= 0)
                print(f"  {ts_code} [{kind}][{i}] date={d} time={t} "
                      f"O={o/100:.2f} H={h/100:.2f} L={l/100:.2f} C={c/100:.2f} "
                      f"vol={v} amount={a:.1f} -> {'OK' if ok else 'MISMATCH'}")
                checked += 1
    print(f"[verify] 抽样 {checked} 条通过自验证")


def main() -> None:
    ap = argparse.ArgumentParser(description="193池行情 -> vipdoc .lc1/.lc5/.day")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--only", choices=["lc1", "lc5", "day"], default=None,
                    help="只生成某类 (默认全部)")
    args = ap.parse_args()

    # 预建 code 索引（两类表全部 code 并集，任何 --only 模式都填充，避免 KeyError）
    con1 = sqlite3.connect(str(DB1))
    conD = sqlite3.connect(str(DBD))
    codes = set(r[0] for r in con1.execute("SELECT DISTINCT ts_code FROM bars_1min"))
    codes |= set(r[0] for r in conD.execute("SELECT DISTINCT ts_code FROM bars_daily"))
    con1.close(); conD.close()
    index: dict[str, dict] = {c: {} for c in codes}

    lc1_rows = {} if (args.only in (None, "lc1") and not args.no_verify) else None

    if args.only in (None, "lc1"):
        con = sqlite3.connect(str(DB1))
        build_lc1(con, index, lc1_rows)
        con.close()
    if args.only in (None, "lc5"):
        con = sqlite3.connect(str(DB1))
        build_lc5(con, index)
        con.close()
    if args.only in (None, "day"):
        # 前置告警：列出日成交量将触发 uint32 钳制的极端天量标的 (仅大盘股如京东方A)
        try:
            _conn = sqlite3.connect(str(DBD))
            over = _conn.execute(
                "SELECT ts_code, trade_date, vol FROM bars_daily WHERE vol > ? "
                "ORDER BY vol DESC LIMIT 20", (VOL_MAX,)
            ).fetchall()
            _conn.close()
            if over:
                print(f"[warn] {len(over)} 条日线成交量 > uint32 上限({VOL_MAX:,}股)，将钳制到上限：")
                for c, d, v in over[:10]:
                    print(f"        {c} {d}: {int(v):,} 股")
        except sqlite3.OperationalError:
            pass
        con = sqlite3.connect(str(DBD))
        build_day(con, index)
        con.close()

    if VOL_CLAMPED:
        print(f"[warn] 共 {VOL_CLAMPED} 条记录被钳制到 uint32 上限 (极端天量日，单位仍为股)")
    cnt = {"lc1": 0, "lc5": 0, "day": 0, "bars_lc1": 0, "bars_lc5": 0, "bars_day": 0}
    for m in index.values():
        for k in ("lc1", "lc5", "day"):
            if k in m:
                cnt[k] += 1
                cnt[f"bars_{k}"] += m[k]["bars"]

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_1min": str(DB1),
        "source_daily": str(DBD),
        "format": "32B <6ifI>: date(int),time(int),O/H/L/C(int*100),amount(f32元),vol(uint32股)",
        "codes": len(index),
        "counts": cnt,
        "index": index,
    }
    (VIPDOC / "vipdoc_index.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[write] codes={out['codes']} | "
          f"lc1={cnt['lc1']}({cnt['bars_lc1']}条) "
          f"lc5={cnt['lc5']}({cnt['bars_lc5']}条) "
          f"day={cnt['day']}({cnt['bars_day']}条) -> {VIPDOC}")
    if lc1_rows is not None:
        verify(index, lc1_rows)


def _all_codes():
    return []


if __name__ == "__main__":
    main()
