# Research scripts（非生产）

实验信号 / CPO 产品轨已迁入本目录。**生产 PRIMARY = score_v3**（根目录 `signal_demo.py`）。

仅在 `RUN_RESEARCH=1` 时由 `daily_core.py` 调用，或手动：

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
python research/signal_demo_experiment_v3.py
```

各脚本顶部会把项目根加入 `sys.path`。
