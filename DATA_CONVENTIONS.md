# 数据口径约定（DATA CONVENTIONS）

> 权威口径文档。读写任何行情/成交数据前先看这里，避免单位/日期格式/复权口径踩坑。
> 最后更新：2026-09-13

## 一、规范单位（canonical units）

新代码统一使用：**成交量 vol = 股（shares），成交额 amount = 元（CNY），价格 = 元，一律不复权（raw）**。

转换关系：
- tushare `daily` 返回 手/千元 → 转规范需 `vol*100`、`amount*1000`
- 1 手 = 100 股；1 千元 = 1000 元

## 二、各存储的实际口径（现状，注意差异）

| 存储 | 路径 | 频率 | trade_date 格式 | vol | amount | 复权 | 说明 |
|---|---|---|---|---|---|---|---|
| `input_data.csv` | data/ | 日 | `YYYY-MM-DD` | **手** | **千元** | raw | 生产主链（score_v3）在读，含因子列 |
| `input_data_with_factors.csv` | data/ | 日 | `YYYY-MM-DD` | **手** | **千元** | raw | 上表派生，大文件 |
| `bars_daily` | data/minute_db/pool_daily.sqlite | 日 | `YYYYMMDD` | 股 | 元 | raw | 新规范化池（193 只，2020~今） |
| `bars_1min` | data/minute_db/pool_1min.sqlite | 1min | `YYYY-MM-DD` | 股 | 元 | raw | 193 池分钟线（近端为主） |
| `bars_min` | data/minute_db/pool_min15.sqlite | 15min(period=15) | `YYYY-MM-DD` | 股 | 元 | raw | 193 池 15 分钟线（滚动累积，喂 ML 日内因子） |

⚠️ 关键坑：
1. **同一只股票、同一天**：`input_data.csv.vol` = `bars_daily.vol / 100`；`input_data.csv.amount` = `bars_daily.amount / 1000`。跨表比量能必须先统一单位，否则错 100 倍且不报错。
2. **三种日期格式并存**：`input_data.csv` 用 `YYYY-MM-DD`，`bars_daily` 用 `YYYYMMDD`，`bars_1min` 用 `YYYY-MM-DD`。join 前必须统一。
3. **权威性**：`input_data.csv` 是历史遗留（手/千元），`bars_daily` 是新的规范口径（股/元）。两者都权威、都别擅自改单位，读的时候各自按上表处理。

## 三、数据源现状（2026-09-13 实测）

| 源 | 频率 | 状态 | 深度 |
|---|---|---|---|
| tushare `daily` | 日 | ✅ 可用（~2次/分，sleep 31s） | 深（2020~今） |
| akshare 新浪 `stock_zh_a_minute` | 1min | ✅ 可用 | 近 5–10 交易日 |
| 新浪 minute `script_fetch_pool_minute_sina.py` | 15min | ✅ 可用（cron 每日） | 滚动 ~121 交易日（upsert 累积） |
| tushare `stk_mins` freq=15min | 15min | ✅ 可用（1次/分钟，193只≈3.2h） | 深（可补 2025-09 前） |
| tushare `stk_mins` | 1min | ❌ 限频 2次/天 | 不可行 |
| TDX/mootdx `get_security_bars` | 1min/日 | ❌ 匿名行情已关停 | 不可用 |
| 通达信客户端本地 `.lc1` | 1min | ❌ Mac版不落地 vipdoc | 不可用 |

## 四、复权约定

- **存储层全部存不复权（raw）**，复权在消费侧按需计算，不要在库里混入复权价。
- `.day` 文件也写 raw（通达信客户端自己会做复权，这是 TDX 的标准做法）。

## 五、财务字段单位（tushare `fina_indicator`）

**口径：该表所有比率类字段都是「百分数」，不是倍数。**

| 字段 | 单位 | 例 | 正确比较方式 |
|---|---|---|---|
| `ocf_to_profit` / `ocf_to_or` | % | `18.76` = 净利润的 18.76% | `>= 100` 才算「现金流覆盖利润」 |
| `roe` | % | `7.39` = 7.39% | 直接比阈值 |
| `grossprofit_margin` | % | `30.1` = 30.1% | 直接比阈值 |
| `tr_yoy` / `or_yoy` / `netprofit_yoy` | % | `45.2` = 同比 +45.2% | 直接比阈值 |
| `debt_to_assets` | % | `55.3` = 资产负债率 55.3% | 直接比阈值 |

⚠️ 历史坑（2026-09-15 修）：`ocf_to_profit` 曾按**倍数**比较（`>= 1.0 / 0.5 / 0.8 / 0.3`）。
百分数下 `>= 1.0` 几乎恒成立 —— 当日池 58% 顶格加满、2.6% 落到第二档，现金流分档**整体失效**。
消费该字段前先确认自己的阈值是百分数（`fetch_pool_fundamentals.py` 里以 `OCF_PCT_*` 常量命名，防再踩）。

## 六、落地约定

1. 新脚本读 OHLCV 一律按"股/元 + raw"处理；读 `input_data.csv` 时显式 `vol*100 / amount*1000`。
2. 分钟线：1min 只有近 5-10 天（akshare 滚动）；**15min 是新主用（新浪滚动~121天每日累积 + tushare 补深历史），日内因子 tail_ret 用它**。
3. 任何新数据落盘，先在本文件补一行口径，再写代码。
