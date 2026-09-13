"""报告输出：Markdown + 关键 CSV。"""
from __future__ import annotations

import json
from typing import Any, Dict

from .config import ResearchConfig


def write_reports(
    panel,
    analysis: Dict[str, Any],
    bt: Dict[str, Any],
    cfg: ResearchConfig,
) -> Dict[str, str]:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, str] = {}

    panel_path = cfg.out_dir / "event_panel.csv"
    panel.to_csv(panel_path, index=False)
    paths["panel"] = str(panel_path)

    if bt.get("trades") is not None and len(bt["trades"]):
        tp = cfg.out_dir / "backtest_trades.csv"
        bt["trades"].to_csv(tp, index=False)
        paths["trades"] = str(tp)
    if bt.get("daily") is not None and len(bt["daily"]):
        dp = cfg.out_dir / "backtest_daily.csv"
        bt["daily"].to_csv(dp, index=False)
        paths["daily"] = str(dp)

    metrics = bt.get("metrics") or {}
    summary = {
        "window": {"start": cfg.start, "end": cfg.end},
        "n_events": int(len(panel)),
        "n_fillable": int((panel["fillable"] == 1).sum()) if "fillable" in panel.columns else None,
        "n_pass": int((panel["pass_filter"] == 1).sum()) if "pass_filter" in panel.columns else None,
        "tech_share": float(panel["is_tech"].mean()) if "is_tech" in panel.columns else None,
        "analysis": analysis,
        "backtest": {k: v for k, v in metrics.items() if k != "monthly"},
        "monthly": metrics.get("monthly"),
        "score_pass": cfg.score_pass,
        "hold_days": cfg.hold_days,
    }
    jp = cfg.out_dir / "summary.json"
    jp.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    paths["summary"] = str(jp)

    md = cfg.out_dir / "report.md"
    tech_line = (
        f"- 科技主线占比：{summary['tech_share']:.1%}"
        if summary["tech_share"] is not None
        else ""
    )
    lines = [
        "# 昨日涨停 → 次日延续 研究报告",
        "",
        f"窗口：{cfg.start} → {cfg.end}",
        "",
        "## 样本",
        f"- 事件数：{len(panel)}",
        f"- 可买（fillable）：{summary['n_fillable']}",
        f"- 过评分线：{summary['n_pass']}",
        tech_line,
        "",
        "## 回测",
        f"- 交易次数：{metrics.get('n_trades')}",
        f"- 胜率：{metrics.get('winrate')}",
        f"- 盈亏比：{metrics.get('payoff')}",
        f"- 年化(粗)：{metrics.get('ann_ret')}",
        f"- 最大回撤：{metrics.get('max_dd')}",
        f"- 夏普：{metrics.get('sharpe')}",
        f"- 科技子集胜率：{metrics.get('tech_winrate')}",
        "",
        "## 口径提醒",
        "- 特征仅用涨停日 L 收盘可知信息；标签从 L+1 起。",
        "- 默认 L+1 open 买入；开盘涨停记 fillable=0。",
        "- 超额收益默认相对同日样本等权（可换指数）。",
        "",
        "## 产出文件",
    ]
    for k, v in {**paths, **(analysis.get("paths") or {})}.items():
        lines.append(f"- {k}: `{v}`")
    md.write_text("\n".join([x for x in lines if x is not None]) + "\n", encoding="utf-8")
    paths["report"] = str(md)
    return paths
