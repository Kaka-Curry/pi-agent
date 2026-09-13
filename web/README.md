# 本机 Web 看板（股票 v3 持仓驾驶舱）

## 安装

```bash
cd adaptive_factor_search
source .venv/bin/activate   # 若已有 venv
pip install -r requirements-web.txt
```

## 启动

**桌面**：双击 `~/Desktop/股票v3看板.command`  
**或**：`run_web_dashboard.command`  
**或**：`streamlit run web/app.py` → http://localhost:8501

## 功能（2026-07 改版）

| 页签 | 说明 |
|------|------|
| **持仓决策** | 主界面：持仓 + score_v3 + TradingView 技术面 + **卖出/减仓/观望/持有/可加** 同一表；下方可选个股看 K 线与完整指标 |
| 单股深挖 | 任意代码查询（非持仓也可） |
| 编辑持仓 | 改 `data/holdings.json` |
| 运行 | 下载→因子→打分→复盘→明日计划 |

- 决策合成：`V3 仓位建议 ⊕ TV 技术面 ⊕ soft/危机闸门`。  
- 危机 / soft 停新开时，不会给出「可加」。
- **砸后拉扫描**：`python scanner_dump_rally.py`（看板「持仓决策」折叠区 / 「运行」页可点）

分钟线（提高砸后拉精度）：
```bash
python script_fetch_focus_minute.py --akshare --date YYYYMMDD --holdings --top
```

## 数据依赖

- `data/holdings.json`
- `output/signal_demo_all.csv`
- `data/input_data.csv`（技术指标）
- `output/tomorrow_position_action_plan.md` / `output/daily_recap_*.md`
- `output/scanner_dump_rally_YYYYMMDD.md`（可选）
