"""post_mortem.py — 事后复盘（与 decision_journal.py 配套）。

对 status=open 且距记录日 ≥ min_hold 天的条目，用 data/quotes_cache.json 的"当前价"
计算前向收益，标记 hit(>0)/miss，写回 journal（status=closed）。
这样系统第一次拥有"建议→结果"的闭环，可证伪、可学习。

依赖：运行前先用 westock data_quote 刷新 data/quotes_cache.json（含被复盘标的现价）。
"""
import json
from datetime import date, timedelta
from pathlib import Path

JNL = Path("data/decision_journal.jsonl")
CACHE = Path("data/quotes_cache.json")
MIN_HOLD = 5  # T+5 起复盘


def main():
    if not JNL.exists():
        print("无决策日志。"); return
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    cur_prices = cache.get("prices", {})
    today = date.today()
    rows, closed = [], 0
    lines = JNL.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines:
        e = json.loads(ln)
        if e["status"] != "open" or e["entry_price"] is None:
            out.append(ln); continue
        age = (today - date.fromisoformat(e["date"])).days
        if age < MIN_HOLD:
            out.append(ln); continue
        cp = cur_prices.get(e["ts_code"])
        if cp is None:
            out.append(ln); continue
        ret = (cp / e["entry_price"] - 1) * 100
        e["exit_price"] = cp
        e["fwd_ret_pct"] = round(ret, 2)
        e["status"] = "closed"
        e["outcome"] = "hit" if ret > 0 else "miss"
        out.append(json.dumps(e, ensure_ascii=False))
        closed += 1
        rows.append(e)
    JNL.write_text("\n".join(out) + "\n", encoding="utf-8")

    # 汇总
    all_e = [json.loads(x) for x in out]
    done = [e for e in all_e if e["status"] == "closed"]
    hits = [e for e in done if e["outcome"] == "hit"]
    print(f"本次复盘 {closed} 条；累计 closed={len(done)}")
    if done:
        hr = len(hits) / len(done)
        avg = sum(e["fwd_ret_pct"] for e in done) / len(done)
        print(f"  命中率={hr:.0%}  平均前向收益={avg:+.2f}%  "
              f"| 胜率>50%且均值>0 = {'✅有edge' if hr>0.5 and avg>0 else '❌无edge'}")
        for e in rows:
            print(f"  {e['date']} {e['ts_code']} {e['name']:<8} {e['type']:<14} "
                  f"entry={e['entry_price']} exit={e['exit_price']} ret={e['fwd_ret_pct']:+.1f}% {e['outcome']}")


if __name__ == "__main__":
    main()
